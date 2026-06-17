# 04 — Database Audit Report

**Project:** Techno-AI (Technossus Website V2 API 1.0)  
**Audit Date:** June 8, 2026  
**Auditor Role:** Database Engineering Lead  
**Audit Scope:** PostgreSQL/pgvector database design, connection management, query patterns, indexing, data integrity, session storage (Redis), migration strategy  
**Database Score: 4.5 / 10**

---

## Executive Summary

The database layer uses PostgreSQL with the pgvector extension for vector storage and Redis for session management. The pgvector client (`pgvector_client.py`) provides a ChromaDB-compatible wrapper that enables the rest of the application to interact with vectors using a familiar interface. However, the database layer has **critical architectural issues** that severely limit production readiness.

The most impactful finding is the use of **synchronous psycopg2 in an async FastAPI application** with a **single shared connection** (no pooling). This creates an event-loop-blocking bottleneck that serializes all database operations through one connection. Additionally, the IVFFlat index configuration is calculated at table creation time and never recalibrated as data grows, leading to degraded search accuracy over time. There are no database migrations framework, no connection health monitoring, no query timeout enforcement, and no backup/recovery procedures documented.

---

## Production Readiness Score

| Category | Score (/10) | Evidence | Rationale |
|---|---|---|---|
| Connection Management | 2 | Single shared psycopg2 connection; no pooling | Critical bottleneck; not thread/async-safe |
| Schema Design | 6 | Flat table with indexed columns; appropriate for vector workload | Good column design; missing audit columns |
| Query Patterns | 5 | Parameterized values but f-string table/column names | SQL injection risk (see Security Audit) |
| Indexing Strategy | 4 | IVFFlat with static list count; no HNSW | Index not recalibrated; suboptimal for growing data |
| Data Integrity | 5 | Primary key constraint; UPSERT for dedup | No foreign keys; no constraints on metadata values |
| Session Storage (Redis) | 7 | Async Redis with TTL; proper serialization | Good implementation; appropriate for use case |
| Migration Strategy | 3 | ALTER TABLE IF NOT EXISTS inline; no migration framework | No version tracking; no rollback capability |
| Backup / Recovery | 1 | No backup procedures documented or automated | Critical gap for production |
| Monitoring | 3 | Health check queries existence; basic count | No connection pool metrics; no query performance tracking |
| **Overall** | **4.5** | | Weighted heavily by connection management and migration gaps |

---

## Files Reviewed

| # | File Path | Database Domain |
|---|---|---|
| 1 | `chatbot/db/pgvector_client.py` | Vector Store Client |
| 2 | `chatbot/db/__init__.py` | Module Init |
| 3 | `chatbot/ingestion/indexer.py` | Data Ingestion |
| 4 | `chatbot/ingestion/pipeline.py` | Ingestion Pipeline |
| 5 | `chatbot/rag/retriever.py` | Query Patterns |
| 6 | `chatbot/memory/session_store.py` | Redis Session Storage |
| 7 | `chatbot/memory/memory_manager.py` | Memory Management |
| 8 | `chatbot/api/endpoints/health.py` | Health Checks |
| 9 | `chatbot/api/endpoints/admin.py` | Admin Operations |
| 10 | `chatbot/api/dependencies.py` | Connection Initialization |
| 11 | `chatbot/config.py` | Database Configuration |
| 12 | `config/settings.yaml` | Settings |
| 13 | `scripts/migrate_chroma_to_pgvector.py` | Migration Script |
| 14 | `docker-compose.yml` | Local PostgreSQL Config |
| 15 | `docker-compose.prod.yml` | Production PostgreSQL Config |

---

## Database Findings

---

### Finding DB-001: Single Shared Connection Without Pooling (Critical Bottleneck)

**File Details**
- **File Name:** pgvector_client.py
- **Full File Path:** `chatbot/db/pgvector_client.py`
- **Module / Component:** Database Client
- **Line Number(s):** 66-73

**Current Assessment**
- **Severity:** **Critical**
- **Category:** Connection Management / Scalability
- **Current Implementation:** The `get_pgvector_collection()` function creates a single `psycopg2.connect()` connection and caches it in a module-level `_collection_cache` dict. This same connection is shared across:
  - All concurrent request handlers in a single worker
  - Retrieval queries (read path)
  - Ingestion/upsert operations (write path)
  - Admin stats queries
  - Health check queries
  
  There is no connection pooling. The connection is synchronous (`psycopg2`), which blocks the asyncio event loop on every database operation. With gunicorn running 2 uvicorn workers, there are exactly 2 database connections total.
- **Risk Description:**
  1. **Event loop blocking:** Every database call blocks the async event loop, preventing other request processing.
  2. **Connection serialization:** Concurrent requests in the same worker are serialized through one connection.
  3. **Connection stale/drop:** If the connection drops (network issue, server restart), there is no reconnection logic. All subsequent requests fail until the worker is restarted.
  4. **Thread safety:** psycopg2 connections are not thread-safe. With uvicorn's potential thread usage, corruption is possible.
- **Business Impact:** Cannot handle concurrent users; single point of failure; cascading failures on connection loss.
- **Production Impact:** P99 latency spikes; potential complete service failure on connection drop.

**Recommendation**
- **Suggested Fix:** Migrate to `asyncpg` with connection pooling (`asyncpg.create_pool()`), or use `psycopg` v3 with `AsyncConnectionPool`. Configure pool with `min_size=2, max_size=10` to handle concurrent requests.
- **Expected Benefit:** Non-blocking database I/O; concurrent query execution; automatic reconnection via pool.
- **Implementation Complexity:** High
- **Risk of Change:** Medium — requires rewriting all database methods to async.

**Code Review**

Existing Code:
```python
# chatbot/db/pgvector_client.py, lines 66-73
def get_pgvector_collection(dsn: str, table_name: str, embedding_dim: int = 768) -> "PgVectorCollection":
    cache_key = f"{dsn}::{table_name}"
    if cache_key in _collection_cache:
        return _collection_cache[cache_key]
    conn = psycopg2.connect(dsn)  # Single connection, no pool
    register_vector(conn)
    # ... table creation ...
    collection = PgVectorCollection(conn=conn, table=table_name, dim=embedding_dim)
    _collection_cache[cache_key] = collection
```

Recommended Code:
```python
# chatbot/db/pgvector_client.py — async with connection pool
import asyncpg
from pgvector.asyncpg import register_vector

_pool: asyncpg.Pool | None = None

async def init_pool(dsn: str, min_size: int = 2, max_size: int = 10) -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(
            dsn, min_size=min_size, max_size=max_size,
            init=register_vector,
            command_timeout=30,
        )
    return _pool

async def close_pool():
    global _pool
    if _pool:
        await _pool.close()
        _pool = None

class PgVectorCollection:
    def __init__(self, pool: asyncpg.Pool, table: str, dim: int):
        self._pool = pool
        self._table = table
        self._dim = dim

    async def count(self) -> int:
        async with self._pool.acquire() as conn:
            return await conn.fetchval(f"SELECT COUNT(*) FROM {self._table}")

    async def query(self, query_embeddings, n_results=10, where=None, include=None) -> dict:
        async with self._pool.acquire() as conn:
            # Each query gets its own connection from pool
            ...
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** High — all callers must be updated to use `await`.
- **Migration Requirements:** Update retriever, indexer, pipeline, admin, health endpoints.
- **Rollback Strategy:** Keep psycopg2 implementation in separate module; feature-flag.

**Validation**
- **Unit Testing Approach:** Test pool initialization, connection acquisition, query execution.
- **Integration Testing Approach:** Load test with concurrent requests; verify no blocking.
- **Security Validation:** Ensure pool DSN is not logged.
- **Performance Validation:** Benchmark concurrent query throughput before/after.
- **Production Verification Steps:** Monitor connection pool metrics; verify P95 latency improvement.

---

### Finding DB-002: No Connection Recovery or Health Monitoring

**File Details**
- **File Name:** pgvector_client.py
- **Full File Path:** `chatbot/db/pgvector_client.py`
- **Module / Component:** Database Client
- **Line Number(s):** 66-73 (initialization), 105-115 (query methods)

**Current Assessment**
- **Severity:** **High**
- **Category:** Reliability / Connection Management
- **Current Implementation:** Once the psycopg2 connection is established, there is no:
  - Connection health checking (keepalive, ping)
  - Automatic reconnection on connection drop
  - Connection timeout configuration
  - Dead connection detection
  
  When a query fails, the exception handler calls `self._conn.rollback()` but does not check if the connection is still valid. A `psycopg2.OperationalError` (connection closed) would cause all subsequent operations to fail permanently.
- **Risk Description:** Azure PostgreSQL connections have idle timeouts (typically 5-30 minutes). After idle periods, the cached connection may be closed server-side. The next query will raise `OperationalError: connection already closed`, and since there's no reconnection logic, the entire worker becomes non-functional.
- **Business Impact:** Complete service outage after idle periods; requires manual worker restart.
- **Production Impact:** Workers become zombies after Azure PostgreSQL idle timeout.

**Recommendation**
- **Suggested Fix:** Implement connection health checking and automatic reconnection. With connection pooling (DB-001), this is handled automatically. As an interim fix, wrap all query methods with connection validation.
- **Expected Benefit:** Self-healing database connections; no manual intervention needed.
- **Implementation Complexity:** Low (interim) to Medium (full pool migration).
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/db/pgvector_client.py — no connection recovery
def count(self) -> int:
    with self._conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {self._table};")
        return cur.fetchone()[0]
    # If connection is dead, this crashes permanently
```

Recommended Code:
```python
# chatbot/db/pgvector_client.py — interim: connection recovery wrapper
def _ensure_connection(self) -> None:
    """Validate and reconnect if the connection is closed or broken."""
    try:
        if self._conn.closed:
            raise psycopg2.OperationalError("Connection closed")
        # Lightweight health check
        with self._conn.cursor() as cur:
            cur.execute("SELECT 1;")
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        log.warning("Database connection lost — reconnecting")
        try:
            self._conn = psycopg2.connect(self._dsn)
            register_vector(self._conn)
            log.info("Database connection re-established")
        except Exception as e:
            log.error(f"Database reconnection failed: {e}")
            raise

def count(self) -> int:
    self._ensure_connection()
    with self._conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {self._table};")
        return cur.fetchone()[0]
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — transparent reconnection.
- **Migration Requirements:** Store DSN in PgVectorCollection for reconnection.
- **Rollback Strategy:** Remove `_ensure_connection()` calls.

**Validation**
- **Unit Testing Approach:** Simulate connection drop; verify reconnection succeeds.
- **Integration Testing Approach:** Kill PostgreSQL connection during test; verify recovery.
- **Security Validation:** Ensure DSN stored securely in instance.
- **Performance Validation:** `SELECT 1` adds <1ms per operation.
- **Production Verification Steps:** Monitor reconnection events in logs; verify uptime improvement.

---

### Finding DB-003: IVFFlat Index Static Configuration Degrades Over Time

**File Details**
- **File Name:** pgvector_client.py
- **Full File Path:** `chatbot/db/pgvector_client.py`
- **Module / Component:** Database Client → Index Management
- **Line Number(s):** 85-91

**Current Assessment**
- **Severity:** Medium
- **Category:** Indexing Strategy / Search Quality
- **Current Implementation:** The IVFFlat index is created at table initialization time with `lists = max(1, min(100, int(row_count ** 0.5)))`. This value is never recalculated when data is added. The IVFFlat index has known limitations:
  - `lists` parameter must be tuned to dataset size. Too few lists → linear scan; too many → missed results.
  - Index is not automatically rebuilt when significant data is added.
  - At 100 rows, `lists=10`; at 10,000 rows, `lists=100`. If the table starts empty and grows to 1000 rows, `lists=1` is used throughout.
  - IVFFlat requires `lists * probes` to cover the search space. With `probes=5` (hardcoded at query time), recall degrades as data grows.
  - pgvector 0.5+ supports HNSW indexing, which provides better recall without tuning and no need for manual list/probe configuration.
- **Risk Description:** As the document corpus grows, retrieval recall degrades silently. Relevant documents may not appear in search results.
- **Business Impact:** Degrading answer quality over time; hard to diagnose because it's gradual.
- **Production Impact:** Retrieval quality loss proportional to data growth.

**Recommendation**
- **Suggested Fix:** 
  1. **Immediate:** Switch from IVFFlat to HNSW index, which provides better recall without manual tuning:
     ```sql
     CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 200);
     ```
  2. **If staying with IVFFlat:** Schedule periodic index rebuilds after ingestion completes.
  3. **Long-term:** Monitor recall metrics and auto-tune index parameters.
- **Expected Benefit:** Better search recall; no manual tuning; consistent quality as data grows.
- **Implementation Complexity:** Low (HNSW switch) to Medium (auto-tuning).
- **Risk of Change:** Low — HNSW is a drop-in replacement for vector similarity search.

**Code Review**

Existing Code:
```python
# chatbot/db/pgvector_client.py, lines 85-91
cur.execute(f"SELECT COUNT(*) FROM {table_name};")
row_count = cur.fetchone()[0]
lists = max(1, min(100, int(row_count ** 0.5))) if row_count >= 10 else 1
cur.execute(_CREATE_INDEX.format(table=table_name, lists=lists))

# Query-time probe setting (line 202)
cur.execute("SET LOCAL ivfflat.probes = 5;")
```

Recommended Code:
```python
# chatbot/db/pgvector_client.py — HNSW index
_CREATE_INDEX = """
CREATE INDEX IF NOT EXISTS {table}_embedding_idx
    ON {table}
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 200);
"""

# Initialization:
cur.execute(_CREATE_INDEX.format(table=table_name))
# No list count tuning needed for HNSW

# Query-time: set ef_search for quality/speed tradeoff
# cur.execute("SET LOCAL hnsw.ef_search = 100;")  -- optional, default 40 is usually good
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — HNSW is transparent to queries using `<=>` operator.
- **Migration Requirements:** Drop existing IVFFlat index; create HNSW index (one-time, may take minutes for large tables).
- **Rollback Strategy:** Drop HNSW index; recreate IVFFlat.

**Validation**
- **Unit Testing Approach:** Test query results with HNSW vs IVFFlat on test dataset.
- **Integration Testing Approach:** Run retrieval quality evaluation before/after index change.
- **Security Validation:** N/A.
- **Performance Validation:** HNSW has higher insert cost but better query performance and recall.
- **Production Verification Steps:** Monitor query latency and retrieval quality metrics after migration.

---

### Finding DB-004: No Database Migration Framework

**File Details**
- **File Name:** pgvector_client.py
- **Full File Path:** `chatbot/db/pgvector_client.py`
- **Module / Component:** Database Client → Schema Management
- **Line Number(s):** 76-84

**Current Assessment**
- **Severity:** High
- **Category:** Schema Management / DevOps
- **Current Implementation:** Schema changes are managed through:
  1. `CREATE TABLE IF NOT EXISTS` in `get_pgvector_collection()` (runs at startup)
  2. `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` for new columns (lines 45-49)
  3. `CREATE INDEX IF NOT EXISTS` for indices
  
  There is no migration framework (Alembic, Flyway, etc.). Schema changes are:
  - Not versioned or tracked
  - Not reversible
  - Applied at application startup (mixing app startup with DDL)
  - Not testable in isolation
  - Not auditable
- **Risk Description:** Adding columns requires deploying code that runs ALTER TABLE at startup. Failed migrations leave the database in an inconsistent state. Schema drift between environments is possible.
- **Business Impact:** Risky schema changes; no rollback capability; potential startup failures.
- **Production Impact:** Application startup performs DDL on production database.

**Recommendation**
- **Suggested Fix:** Adopt Alembic (SQLAlchemy's migration tool) for schema version management. Move all DDL out of application startup code. Run migrations as a separate step in the CI/CD pipeline.
- **Expected Benefit:** Versioned, reversible, auditable schema changes; clean separation of DDL from application startup.
- **Implementation Complexity:** Medium
- **Risk of Change:** Low — additive; current inline DDL continues to work during transition.

**Code Review**

Existing Code:
```python
# chatbot/db/pgvector_client.py, lines 76-84
# DDL at application startup
with conn.cursor() as cur:
    cur.execute(_CREATE_EXTENSION)
    cur.execute(_CREATE_TABLE.format(table=table_name, dim=embedding_dim))
    for alter_sql in _ALTER_ADD_PERSON_COLS:
        try:
            cur.execute(alter_sql.format(table=table_name))
        except Exception:
            conn.rollback()
```

Recommended Code:
```python
# alembic/versions/001_initial_schema.py
def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "chunks",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("document", sa.Text, nullable=False, server_default=""),
        sa.Column("embedding", Vector(768)),
        # ... all columns ...
    )
    op.create_index("chunks_embedding_idx", "chunks", ["embedding"],
                    postgresql_using="hnsw",
                    postgresql_ops={"embedding": "vector_cosine_ops"})

def downgrade():
    op.drop_table("chunks")

# alembic/versions/002_add_person_columns.py
def upgrade():
    op.add_column("chunks", sa.Column("person_name", sa.Text, server_default=""))
    op.add_column("chunks", sa.Column("role_title", sa.Text, server_default=""))
    op.add_column("chunks", sa.Column("entity_type", sa.Text, server_default=""))

def downgrade():
    op.drop_column("chunks", "entity_type")
    op.drop_column("chunks", "role_title")
    op.drop_column("chunks", "person_name")
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — Alembic is additive; existing schema unchanged.
- **Migration Requirements:** Initialize Alembic project; create initial migration from current schema.
- **Rollback Strategy:** Alembic provides built-in `downgrade` commands.

**Validation**
- **Unit Testing Approach:** Test migration up/down on test database.
- **Integration Testing Approach:** Run full migration chain on fresh database.
- **Security Validation:** Migrations should not contain credentials.
- **Performance Validation:** Migrations run once; no runtime impact.
- **Production Verification Steps:** Run migrations on staging; verify schema matches production.

---

### Finding DB-005: No Query Timeout Enforcement

**File Details**
- **File Name:** pgvector_client.py
- **Full File Path:** `chatbot/db/pgvector_client.py`
- **Module / Component:** Database Client
- **Line Number(s):** 189-207 (query method)

**Current Assessment**
- **Severity:** Medium
- **Category:** Reliability / Resource Management
- **Current Implementation:** Database queries have no timeout configured:
  - `psycopg2.connect()` has no `connect_timeout` parameter
  - No `statement_timeout` is set on the connection or session
  - The ANN search query can potentially take minutes if the index is corrupted or the table is very large
  - The only timeout is the gunicorn worker timeout (120s in startup.sh), which kills the entire worker
- **Risk Description:** A slow or runaway query blocks the worker indefinitely. With a single connection per worker, one slow query blocks all subsequent requests on that worker.
- **Business Impact:** Single slow query causes cascading service degradation.
- **Production Impact:** Worker becomes unresponsive until gunicorn kills it after 120s.

**Recommendation**
- **Suggested Fix:** Set `statement_timeout` on the connection and `connect_timeout` on connection creation.
- **Expected Benefit:** Fast failure for slow queries; predictable error handling.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/db/pgvector_client.py — no timeouts
conn = psycopg2.connect(dsn)
```

Recommended Code:
```python
# chatbot/db/pgvector_client.py — with timeouts
conn = psycopg2.connect(dsn, connect_timeout=10)
with conn.cursor() as cur:
    cur.execute("SET statement_timeout = '10s';")  # 10-second query timeout
    cur.execute("SET lock_timeout = '5s';")        # 5-second lock wait timeout
conn.commit()
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** Low — queries that take >10s will now fail (which is desirable).
- **Migration Requirements:** None.
- **Rollback Strategy:** Remove timeout settings.

**Validation**
- **Unit Testing Approach:** Test that slow queries are terminated.
- **Integration Testing Approach:** Verify normal queries complete within timeout.
- **Security Validation:** Timeouts prevent DoS via expensive queries.
- **Performance Validation:** N/A — timeouts only trigger on abnormally slow queries.
- **Production Verification Steps:** Monitor query timeout errors in logs.

---

### Finding DB-006: Cache Key Contains Full DSN (Including Credentials)

**File Details**
- **File Name:** pgvector_client.py
- **Full File Path:** `chatbot/db/pgvector_client.py`
- **Module / Component:** Database Client
- **Line Number(s):** 67

**Current Assessment**
- **Severity:** Medium
- **Category:** Security / Information Disclosure
- **Current Implementation:** The collection cache key is `f"{dsn}::{table_name}"`, which embeds the full DSN including username and password. If the `_collection_cache` dict is ever logged, serialized, or exposed via debugging, credentials are leaked.
- **Risk Description:** Credential exposure through cache key inspection.
- **Business Impact:** Credential leakage via debug output or error messages.
- **Production Impact:** Low probability but avoidable risk.

**Recommendation**
- **Suggested Fix:** Hash the DSN or use only the non-sensitive parts (hostname + database + table) as the cache key.
- **Expected Benefit:** No credentials in data structures.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
cache_key = f"{dsn}::{table_name}"
```

Recommended Code:
```python
import hashlib
cache_key = f"{hashlib.sha256(dsn.encode()).hexdigest()[:16]}::{table_name}"
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None.
- **Migration Requirements:** None.
- **Rollback Strategy:** Restore plain DSN cache key.

**Validation**
- **Unit Testing Approach:** Verify cache key does not contain credentials.
- **Integration Testing Approach:** Verify caching still works correctly.
- **Security Validation:** Inspect `_collection_cache.keys()`.
- **Performance Validation:** N/A.
- **Production Verification Steps:** N/A.

---

### Finding DB-007: Upsert Batch Size Not Configurable

**File Details**
- **File Name:** pgvector_client.py, indexer.py
- **Full File Path:** `chatbot/db/pgvector_client.py`, `chatbot/ingestion/indexer.py`
- **Module / Component:** Database Client / Ingestion
- **Line Number(s):** pgvector_client.py:140 (page_size=100), indexer.py:13 (PG_MAX_BATCH=500)

**Current Assessment**
- **Severity:** Low
- **Category:** Configuration / Performance Tuning
- **Current Implementation:** Two hardcoded batch sizes control ingestion performance:
  - `psycopg2.extras.execute_batch(cur, sql, rows, page_size=100)` — 100 rows per round-trip
  - `PG_MAX_BATCH = 500` — 500 chunks per indexer batch
  
  These values may not be optimal for all deployment scenarios. Azure PostgreSQL has different network latency characteristics than local PostgreSQL. Larger batch sizes reduce round-trips but increase memory usage and lock duration.
- **Risk Description:** Suboptimal ingestion performance; no tuning without code changes.
- **Business Impact:** Slower ingestion; not critical.
- **Production Impact:** Negligible — ingestion is an offline batch operation.

**Recommendation**
- **Suggested Fix:** Make batch sizes configurable via `VectorStoreConfig` or environment variables.
- **Expected Benefit:** Tunable ingestion performance per environment.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/ingestion/indexer.py
PG_MAX_BATCH = 500
```

Recommended Code:
```python
# chatbot/config.py — add to VectorStoreConfig
@dataclass
class VectorStoreConfig:
    # ... existing fields ...
    upsert_batch_size: int = 500
    upsert_page_size: int = 100
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — defaults match current behavior.
- **Migration Requirements:** None.
- **Rollback Strategy:** Revert to hardcoded values.

**Validation**
- **Unit Testing Approach:** Test ingestion with various batch sizes.
- **Integration Testing Approach:** Full ingestion pipeline test.
- **Security Validation:** N/A.
- **Performance Validation:** Benchmark ingestion with different batch sizes.
- **Production Verification Steps:** Monitor ingestion duration.

---

### Finding DB-008: InMemorySessionStore Has No Size Limit or Eviction

**File Details**
- **File Name:** session_store.py
- **Full File Path:** `chatbot/memory/session_store.py`
- **Module / Component:** Memory → Session Storage
- **Line Number(s):** 22-33

**Current Assessment**
- **Severity:** Medium
- **Category:** Resource Management / Memory Safety
- **Current Implementation:** The `InMemorySessionStore` uses a plain `dict` with no:
  - Maximum session count
  - TTL/expiration (unlike RedisSessionStore which has `ttl_seconds=1800`)
  - LRU eviction
  
  In production, the app defaults to in-memory if Redis is unavailable (graceful fallback). Sessions accumulate indefinitely, consuming memory proportional to unique visitors.
- **Risk Description:** Memory leak in development and potentially in production if Redis fails. Each session with 5 turns is ~5-10KB. After 10,000 unique sessions, ~50-100MB consumed.
- **Business Impact:** Application memory pressure; potential OOM.
- **Production Impact:** Low if Redis is always available; high if Redis fails and sessions fall back to in-memory.

**Recommendation**
- **Suggested Fix:** Add TTL and max-size eviction to `InMemorySessionStore`. Use an ordered dict with size limit and timestamp-based cleanup.
- **Expected Benefit:** Bounded memory usage; automatic cleanup of stale sessions.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/memory/session_store.py
class InMemorySessionStore:
    def __init__(self):
        self._store: dict[str, List[ConversationTurn]] = {}

    async def set(self, session_id: str, turns: List[ConversationTurn]) -> None:
        self._store[session_id] = list(turns)  # Never evicted
```

Recommended Code:
```python
class InMemorySessionStore:
    def __init__(self, max_sessions: int = 10_000, ttl_seconds: int = 1800):
        self._store: dict[str, tuple[float, List[ConversationTurn]]] = {}
        self._max_sessions = max_sessions
        self._ttl = ttl_seconds

    async def get(self, session_id: str) -> List[ConversationTurn]:
        entry = self._store.get(session_id)
        if entry is None:
            return []
        timestamp, turns = entry
        if time.monotonic() - timestamp > self._ttl:
            del self._store[session_id]
            return []
        return list(turns)

    async def set(self, session_id: str, turns: List[ConversationTurn]) -> None:
        if len(self._store) >= self._max_sessions:
            self._evict_oldest()
        self._store[session_id] = (time.monotonic(), list(turns))

    def _evict_oldest(self):
        if not self._store:
            return
        oldest_key = min(self._store, key=lambda k: self._store[k][0])
        del self._store[oldest_key]
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — TTL matches Redis behavior.
- **Migration Requirements:** None.
- **Rollback Strategy:** Remove eviction logic.

**Validation**
- **Unit Testing Approach:** Test TTL expiration and max-size eviction.
- **Integration Testing Approach:** Verify session expiry in development mode.
- **Security Validation:** Expired sessions are properly cleaned up (data minimization).
- **Performance Validation:** Eviction adds negligible overhead.
- **Production Verification Steps:** Monitor session store memory usage.

---

### Finding DB-009: No Database Backup or Recovery Procedures

**File Details**
- **File Name:** N/A — no backup configuration exists
- **Full File Path:** N/A
- **Module / Component:** Operations / Data Protection
- **Line Number(s):** N/A

**Current Assessment**
- **Severity:** High
- **Category:** Data Protection / Disaster Recovery
- **Current Implementation:** There are no documented or automated backup procedures for:
  - PostgreSQL vector store data
  - Redis session data (acceptable — ephemeral by nature)
  - Crawled/ingested content in `data/crawled/`
  
  Azure PostgreSQL Flexible Server provides automatic backups with 7-day retention by default, but:
  - This is not configured or documented in the codebase
  - No point-in-time recovery procedure is documented
  - No backup verification (restore testing) is performed
  - No cross-region backup replication
- **Risk Description:** Data loss from accidental deletion, corruption, or region failure. The `collection.delete()` call in `pipeline.py` full-mode ingestion deletes all data before re-ingesting — a failure during re-ingestion leaves an empty table.
- **Business Impact:** Complete knowledge base loss; chatbot becomes non-functional; re-ingestion required.
- **Production Impact:** Potential data loss with no recovery path.

**Recommendation**
- **Suggested Fix:** 
  1. Document Azure PostgreSQL automatic backup configuration and restore procedures.
  2. Add a pre-ingestion backup step before `collection.delete()` in full-mode.
  3. Consider using a staging table pattern: ingest into a staging table, then swap atomically.
  4. Set up cross-region backup replication if required by SLA.
- **Expected Benefit:** Documented recovery procedures; protected against ingestion failures.
- **Implementation Complexity:** Low (documentation) to Medium (staging table).
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
# chatbot/ingestion/pipeline.py — destructive full ingestion
if mode == "full":
    log.info("Full ingestion: clearing existing collection...")
    collection.delete()  # Deletes ALL data before re-ingesting!
    # If ingestion fails after this point, the table is empty
```

Recommended Code:
```python
# chatbot/ingestion/pipeline.py — safe full ingestion with staging table
if mode == "full":
    log.info("Full ingestion: using staging table pattern")
    staging_table = f"{config.vector_store.table_name}_staging"
    staging_collection = get_pgvector_collection(
        config.vector_store.dsn, staging_table, config.vector_store.embedding_dim
    )
    staging_collection.delete()
    # Ingest into staging table...
    # After successful ingestion:
    _swap_tables(collection._conn, config.vector_store.table_name, staging_table)
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None — operational procedure change.
- **Migration Requirements:** Create staging table; update ingestion pipeline.
- **Rollback Strategy:** Revert to direct delete + ingest pattern.

**Validation**
- **Unit Testing Approach:** Test staging table swap.
- **Integration Testing Approach:** Simulate ingestion failure; verify original data preserved.
- **Security Validation:** Staging table has same access controls.
- **Performance Validation:** Table swap is atomic; no additional query latency.
- **Production Verification Steps:** Run full ingestion with staging; verify zero-downtime swap.

---

### Finding DB-010: Redis Session Store Has No Connection Pool Configuration

**File Details**
- **File Name:** session_store.py
- **Full File Path:** `chatbot/memory/session_store.py`
- **Module / Component:** Memory → Redis Session Store
- **Line Number(s):** 42-47

**Current Assessment**
- **Severity:** Low
- **Category:** Connection Management
- **Current Implementation:** The `RedisSessionStore` creates a single `aioredis.from_url()` connection. While `redis.asyncio.from_url()` actually creates a connection pool by default (with `max_connections=None`, meaning unlimited), the pool configuration is not explicit:
  - No `max_connections` limit
  - No `socket_timeout`
  - No `socket_connect_timeout`
  - No `retry` configuration
  - No `health_check_interval`
- **Risk Description:** Unbounded connection creation under load; no timeout on hung connections.
- **Business Impact:** Potential connection exhaustion; hanging requests on Redis issues.
- **Production Impact:** Low — Redis operations are fast and lightweight.

**Recommendation**
- **Suggested Fix:** Explicitly configure the Redis connection pool with limits and timeouts.
- **Expected Benefit:** Predictable resource usage; fast failure on Redis issues.
- **Implementation Complexity:** Low
- **Risk of Change:** Low

**Code Review**

Existing Code:
```python
self._client = aioredis.from_url(self._redis_url, decode_responses=True)
```

Recommended Code:
```python
self._client = aioredis.from_url(
    self._redis_url,
    decode_responses=True,
    max_connections=20,
    socket_timeout=5.0,
    socket_connect_timeout=5.0,
    health_check_interval=30,
    retry_on_timeout=True,
)
```

**Compatibility Analysis**
- **Backward Compatibility Impact:** None.
- **Migration Requirements:** None.
- **Rollback Strategy:** Remove explicit parameters.

**Validation**
- **Unit Testing Approach:** Test with various Redis failure scenarios.
- **Integration Testing Approach:** Load test session operations.
- **Security Validation:** N/A.
- **Performance Validation:** Verify no connection exhaustion under load.
- **Production Verification Steps:** Monitor Redis connection count.

---

## Database Architecture Assessment

### Current Architecture

```
                    ┌──────────────────────┐
                    │  FastAPI Workers (2)  │
                    │  (async uvicorn)      │
                    └────────┬─────────────┘
                             │ BLOCKING (psycopg2)
                    ┌────────▼─────────────┐
                    │  1 Connection Each    │
                    │  (no pool)            │
                    └────────┬─────────────┘
                             │
              ┌──────────────▼──────────────┐
              │  Azure PostgreSQL            │
              │  + pgvector extension        │
              │  IVFFlat index               │
              │  (Flexible Server)           │
              └─────────────────────────────┘
```

### Recommended Architecture

```
                    ┌──────────────────────┐
                    │  FastAPI Workers (2+) │
                    │  (async uvicorn)      │
                    └────────┬─────────────┘
                             │ NON-BLOCKING (asyncpg)
                    ┌────────▼─────────────┐
                    │  Connection Pool      │
                    │  (min=2, max=10)      │
                    │  health checks        │
                    │  auto-reconnect       │
                    └────────┬─────────────┘
                             │
              ┌──────────────▼──────────────┐
              │  Azure PostgreSQL            │
              │  + pgvector extension        │
              │  HNSW index                  │
              │  Alembic-managed schema      │
              │  Automated backups           │
              └─────────────────────────────┘
```

---

## Remediation Plan

### P0 — Immediate (this sprint)
1. **DB-005:** Add query timeouts (`statement_timeout`, `connect_timeout`)
2. **DB-006:** Hash DSN in cache keys
3. **DB-002:** Add connection recovery wrapper (interim fix)

### P1 — Urgent (next 2 weeks)
4. **DB-003:** Migrate from IVFFlat to HNSW index
5. **DB-008:** Add TTL and size limits to InMemorySessionStore
6. **DB-010:** Configure Redis connection pool explicitly

### P2 — Important (next month)
7. **DB-001:** Migrate to asyncpg with connection pooling
8. **DB-004:** Adopt Alembic migration framework
9. **DB-009:** Document backup procedures; implement staging table ingestion
10. **DB-007:** Make batch sizes configurable

---

**Report Status:** COMPLETE  
**Files Reviewed:** 15  
**Findings:** 10  
**Critical Severity:** 1  
**High Severity:** 3  
**Next Audit:** 05-Performance-Audit.md
