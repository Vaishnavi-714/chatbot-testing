# ChromaDB → pgvector Migration Plan

**Scope:** Replace the vector storage layer only — ChromaDB out, PostgreSQL + pgvector in.
**Unchanged:** crawler logic, ingestion/chunking logic, embedding logic, retrieval flow, reranker, prompt logic, API contracts, frontend, session memory, all other services.

---

## 1. What Changes and What Stays the Same

### Files that must change

| File | Why |
|---|---|
| `chatbot/db/chroma_client.py` | Replace entirely with a pgvector client |
| `chatbot/main.py` | Swap `get_chroma_collection` import → `get_pgvector_collection` |
| `chatbot/api/endpoints/admin.py` | Same import swap + update `collection.count()` call in `/admin/stats` |
| `chatbot/ingestion/pipeline.py` | Swap import; adapt `collection.delete()` and `_load_existing_hashes()` calls |
| `chatbot/ingestion/indexer.py` | Replace `collection.upsert()` with pgvector INSERT ON CONFLICT |
| `chatbot/rag/retriever.py` | Replace `collection.query()` and `where` filter syntax with SQL |
| `chatbot/config.py` | Add pgvector DSN fields; remove ChromaDB-only env vars |
| `config/settings.yaml` | Change `type: chroma` → `type: pgvector`; add DSN config |
| `docker-compose.yml` | Remove `chromadb` service; add `postgres` service with pgvector image |
| `requirements.txt` | Remove `chromadb`; add `psycopg2-binary`, `pgvector` |
| `chatbot/tests/test_retriever.py` | Update mocks from ChromaDB to `PgVectorCollection` |

### Files that must NOT change

`chunker.py`, `embedder.py`, `pipeline.py` (chunking/embedding logic), all `rag/` files except `retriever.py`, all `conversation/`, `memory/`, `models/`, `crawler/`, `frontend/`, `api/endpoints/chat.py`, `api/endpoints/health.py`, all middleware.

---

## 2. Architecture Decision: Adapter Pattern

Rather than rewriting `retriever.py` and `indexer.py` from scratch, introduce a **`PgVectorCollection`** class that exposes the same surface the rest of the code already calls:

```
collection.upsert(ids, embeddings, documents, metadatas)
collection.query(query_embeddings, n_results, include, where)
collection.count()
collection.delete(where)
collection.get(include)
```

This means `indexer.py` and the bulk of `retriever.py` need only surgical changes (the ChromaDB `where` dict syntax → SQL translation), not rewrites. The rest of the call sites (`main.py`, `admin.py`, `pipeline.py`) only need their import line changed.

---

## 3. PostgreSQL Schema

One table holds all chunks. Run this DDL once at startup (idempotent):

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS chunks (
    id               TEXT PRIMARY KEY,
    document         TEXT NOT NULL,
    embedding        vector(768),          -- match your embedding model dimension
    url              TEXT DEFAULT '',
    title            TEXT DEFAULT '',
    page_type        TEXT DEFAULT 'page',
    chunk_index      INTEGER DEFAULT 0,
    heading_context  TEXT DEFAULT '',
    content_hash     TEXT DEFAULT '',
    parent_url       TEXT DEFAULT '',
    relationship_type TEXT DEFAULT '',
    depth            INTEGER DEFAULT 0,
    child_count      INTEGER DEFAULT 0
);

-- IVFFlat index for approximate nearest-neighbour (cosine distance)
-- Build AFTER bulk load; drop and recreate after full re-ingestion.
CREATE INDEX IF NOT EXISTS chunks_embedding_idx
    ON chunks
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);
```

> **Embedding dimension:** `nomic-embed-text` produces 768-dimensional vectors. If you change the model, drop and recreate the `embedding` column and index.

---

## 4. Step-by-Step Implementation

### Step 1 — Add Python dependencies

**`requirements.txt`** — remove `chromadb==0.5.3`, add:

```
psycopg2-binary==2.9.9
pgvector==0.3.2
```

`psycopg2-binary` is the sync PostgreSQL driver. `pgvector` is the official Python helper that registers the `vector` type with psycopg2 and provides `register_vector()`.

---

### Step 2 — Update `config/settings.yaml`

Replace the `vector_store` block:

```yaml
# BEFORE
chatbot:
  vector_store:
    type: "chroma"
    persist_dir: "data/vectorstore"   # Override: CHROMA_PERSIST_DIR
    collection_name: "technossus_kb"  # Override: CHROMA_COLLECTION_NAME
    top_k_retrieval: 20
    top_k_rerank: 5
    min_retrieval_score: 0.60

# AFTER
chatbot:
  vector_store:
    type: "pgvector"
    dsn: "postgresql://technoai:technoai@localhost:5432/technoai"  # Override: PGVECTOR_DSN
    table_name: "chunks"              # Override: PGVECTOR_TABLE
    embedding_dim: 768                # must match embedding model output
    top_k_retrieval: 20
    top_k_rerank: 5
    min_retrieval_score: 0.60
```

---

### Step 3 — Update `chatbot/config.py`

Replace `VectorStoreConfig` and its loader section:

```python
# BEFORE
@dataclass
class VectorStoreConfig:
    type: str = "chroma"
    persist_dir: str = "data/vectorstore"
    collection_name: str = "technossus_kb"
    top_k_retrieval: int = 20
    top_k_rerank: int = 5
    min_retrieval_score: float = 0.60

# AFTER
@dataclass
class VectorStoreConfig:
    type: str = "pgvector"
    dsn: str = "postgresql://technoai:technoai@localhost:5432/technoai"
    table_name: str = "chunks"
    embedding_dim: int = 768
    top_k_retrieval: int = 20
    top_k_rerank: int = 5
    min_retrieval_score: float = 0.60
```

In `load_config()`, update the `VectorStoreConfig(...)` constructor call:

```python
# BEFORE
vector_store=VectorStoreConfig(
    persist_dir=os.getenv("CHROMA_PERSIST_DIR", vs.get("persist_dir", "data/vectorstore")),
    collection_name=os.getenv("CHROMA_COLLECTION_NAME", vs.get("collection_name", "technossus_kb")),
    top_k_retrieval=int(vs.get("top_k_retrieval", 20)),
    top_k_rerank=int(vs.get("top_k_rerank", 5)),
    min_retrieval_score=float(vs.get("min_retrieval_score", 0.60)),
),

# AFTER
vector_store=VectorStoreConfig(
    type=vs.get("type", "pgvector"),
    dsn=os.getenv("PGVECTOR_DSN", vs.get("dsn", "postgresql://technoai:technoai@localhost:5432/technoai")),
    table_name=os.getenv("PGVECTOR_TABLE", vs.get("table_name", "chunks")),
    embedding_dim=int(vs.get("embedding_dim", 768)),
    top_k_retrieval=int(vs.get("top_k_retrieval", 20)),
    top_k_rerank=int(vs.get("top_k_rerank", 5)),
    min_retrieval_score=float(vs.get("min_retrieval_score", 0.60)),
),
```

---

### Step 4 — Create `chatbot/db/pgvector_client.py` (replaces `chroma_client.py`)

This is the core of the migration. The file provides `get_pgvector_collection()` and `clear_collection_cache()` — the same public surface as `chroma_client.py` — plus the `PgVectorCollection` adapter class.

```python
"""pgvector client — drop-in replacement for chroma_client.py.

Exposes get_pgvector_collection() and PgVectorCollection, which mirror
the ChromaDB collection interface used by indexer.py and retriever.py.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional

import psycopg2
import psycopg2.extras
from pgvector.psycopg2 import register_vector

log = logging.getLogger(__name__)

_collection_cache: dict = {}

# ---------------------------------------------------------------------------
# DDL — run once at startup
# ---------------------------------------------------------------------------
_CREATE_EXTENSION = "CREATE EXTENSION IF NOT EXISTS vector;"

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS {table} (
    id                TEXT PRIMARY KEY,
    document          TEXT NOT NULL DEFAULT '',
    embedding         vector({dim}),
    url               TEXT DEFAULT '',
    title             TEXT DEFAULT '',
    page_type         TEXT DEFAULT 'page',
    chunk_index       INTEGER DEFAULT 0,
    heading_context   TEXT DEFAULT '',
    content_hash      TEXT DEFAULT '',
    parent_url        TEXT DEFAULT '',
    relationship_type TEXT DEFAULT '',
    depth             INTEGER DEFAULT 0,
    child_count       INTEGER DEFAULT 0
);
"""

_CREATE_INDEX = """
CREATE INDEX IF NOT EXISTS {table}_embedding_idx
    ON {table}
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);
"""

# Metadata column names (must match _CREATE_TABLE above)
_META_COLS = [
    "url", "title", "page_type", "chunk_index", "heading_context",
    "content_hash", "parent_url", "relationship_type", "depth", "child_count",
]


# ---------------------------------------------------------------------------
# Public factory
# ---------------------------------------------------------------------------

def get_pgvector_collection(dsn: str, table_name: str, embedding_dim: int = 768) -> "PgVectorCollection":
    """Return (or create) a PgVectorCollection. Cached after first call."""
    cache_key = f"{dsn}::{table_name}"
    if cache_key in _collection_cache:
        return _collection_cache[cache_key]

    try:
        conn = psycopg2.connect(dsn)
        register_vector(conn)
        conn.autocommit = False

        with conn.cursor() as cur:
            cur.execute(_CREATE_EXTENSION)
            cur.execute(_CREATE_TABLE.format(table=table_name, dim=embedding_dim))
            # Index creation is best-effort; skip if table is empty (IVFFlat needs rows)
            try:
                cur.execute(_CREATE_INDEX.format(table=table_name))
            except Exception:
                conn.rollback()
            conn.commit()

        collection = PgVectorCollection(conn=conn, table=table_name, dim=embedding_dim)
        _collection_cache[cache_key] = collection
        log.info(f"pgvector collection '{table_name}' ready. Rows: {collection.count()}")
        return collection

    except Exception as e:
        log.error(f"Failed to initialize pgvector: {e}")
        raise


def clear_collection_cache():
    """Close all cached connections and clear the cache."""
    for col in _collection_cache.values():
        try:
            col._conn.close()
        except Exception:
            pass
    _collection_cache.clear()


# ---------------------------------------------------------------------------
# Adapter class — mirrors the ChromaDB collection API
# ---------------------------------------------------------------------------

class PgVectorCollection:
    """Wraps a psycopg2 connection and exposes ChromaDB-compatible methods."""

    def __init__(self, conn, table: str, dim: int):
        self._conn = conn
        self._table = table
        self._dim = dim

    # ------------------------------------------------------------------
    # count()
    # ------------------------------------------------------------------
    def count(self) -> int:
        with self._conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM {self._table};")
            return cur.fetchone()[0]

    # ------------------------------------------------------------------
    # upsert()  — mirrors collection.upsert(ids, embeddings, documents, metadatas)
    # ------------------------------------------------------------------
    def upsert(
        self,
        ids: List[str],
        embeddings: List[List[float]],
        documents: List[str],
        metadatas: List[dict],
    ) -> None:
        cols = ["id", "document", "embedding"] + _META_COLS
        placeholders = ", ".join(["%s"] * len(cols))
        conflict_set = ", ".join(
            f"{c} = EXCLUDED.{c}"
            for c in cols
            if c != "id"
        )
        sql = (
            f"INSERT INTO {self._table} ({', '.join(cols)}) "
            f"VALUES ({placeholders}) "
            f"ON CONFLICT (id) DO UPDATE SET {conflict_set};"
        )

        rows = []
        for i, id_ in enumerate(ids):
            meta = metadatas[i] if i < len(metadatas) else {}
            row = (
                id_,
                documents[i] if i < len(documents) else "",
                embeddings[i] if i < len(embeddings) else None,
                meta.get("url", ""),
                meta.get("title", ""),
                meta.get("page_type", "page"),
                meta.get("chunk_index", 0),
                meta.get("heading_context", ""),
                meta.get("content_hash", ""),
                meta.get("parent_url", ""),
                meta.get("relationship_type", ""),
                meta.get("depth", 0),
                meta.get("child_count", 0),
            )
            rows.append(row)

        try:
            with self._conn.cursor() as cur:
                psycopg2.extras.execute_batch(cur, sql, rows, page_size=100)
            self._conn.commit()
        except Exception as e:
            self._conn.rollback()
            raise RuntimeError(f"pgvector upsert failed: {e}") from e

    # ------------------------------------------------------------------
    # query()  — mirrors collection.query(query_embeddings, n_results, include, where)
    # ------------------------------------------------------------------
    def query(
        self,
        query_embeddings: List[List[float]],
        n_results: int = 10,
        include: Optional[List[str]] = None,
        where: Optional[dict] = None,
    ) -> dict:
        """Return a dict shaped like ChromaDB query results."""
        if not query_embeddings:
            return {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}

        query_vec = query_embeddings[0]
        where_clause, where_params = _build_where(where)

        sql = f"""
            SELECT id, document, embedding {_meta_select()},
                   (embedding <=> %s::vector) AS distance
            FROM {self._table}
            {where_clause}
            ORDER BY embedding <=> %s::vector
            LIMIT %s;
        """
        params = [query_vec] + where_params + [query_vec, n_results]

        try:
            with self._conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
                cur.execute(sql, params)
                rows = cur.fetchall()
        except Exception as e:
            self._conn.rollback()
            raise RuntimeError(f"pgvector query failed: {e}") from e

        ids, docs, metas, dists = [], [], [], []
        for row in rows:
            ids.append(row["id"])
            docs.append(row["document"])
            metas.append({c: row[c] for c in _META_COLS})
            dists.append(float(row["distance"]))

        return {
            "ids": [ids],
            "documents": [docs],
            "metadatas": [metas],
            "distances": [dists],
        }

    # ------------------------------------------------------------------
    # delete()  — mirrors collection.delete(where)
    # ------------------------------------------------------------------
    def delete(self, where: Optional[dict] = None) -> None:
        if where is None:
            # Delete everything
            sql = f"DELETE FROM {self._table};"
            params: list = []
        else:
            where_clause, params = _build_where(where)
            if not where_clause:
                sql = f"DELETE FROM {self._table};"
            else:
                sql = f"DELETE FROM {self._table} {where_clause};"
        try:
            with self._conn.cursor() as cur:
                cur.execute(sql, params)
            self._conn.commit()
        except Exception as e:
            self._conn.rollback()
            raise RuntimeError(f"pgvector delete failed: {e}") from e

    # ------------------------------------------------------------------
    # get()  — mirrors collection.get(include)
    # Used by _load_existing_hashes() in pipeline.py to get all metadatas
    # ------------------------------------------------------------------
    def get(self, include: Optional[List[str]] = None) -> dict:
        sql = f"SELECT id, document {_meta_select()} FROM {self._table};"
        try:
            with self._conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
                cur.execute(sql)
                rows = cur.fetchall()
        except Exception as e:
            self._conn.rollback()
            raise RuntimeError(f"pgvector get failed: {e}") from e

        ids, docs, metas = [], [], []
        for row in rows:
            ids.append(row["id"])
            docs.append(row["document"])
            metas.append({c: row[c] for c in _META_COLS})
        return {"ids": ids, "documents": docs, "metadatas": metas}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _meta_select() -> str:
    """Returns ', col1, col2, ...' for all metadata columns."""
    return ", " + ", ".join(_META_COLS)


def _build_where(where: Optional[dict]) -> tuple[str, list]:
    """
    Translate a ChromaDB where dict into a SQL WHERE clause + params list.

    Supported patterns (the only ones used in retriever.py):
      {"key": "value"}
      {"$and": [{"key": "value"}, ...]}
      {"key": {"$gte": value}}   (used in pipeline.py full-flush delete)
    """
    if not where:
        return "", []

    clauses, params = _parse_filter(where)
    if not clauses:
        return "", []
    return "WHERE " + " AND ".join(clauses), params


def _parse_filter(f: dict) -> tuple[list, list]:
    clauses: list = []
    params: list = []

    if "$and" in f:
        for sub in f["$and"]:
            sub_clauses, sub_params = _parse_filter(sub)
            clauses.extend(sub_clauses)
            params.extend(sub_params)
        return clauses, params

    for key, val in f.items():
        if key.startswith("$"):
            continue  # top-level operators handled above
        if isinstance(val, dict):
            # Operator filter e.g. {"chunk_index": {"$gte": 0}}
            for op, op_val in val.items():
                sql_op = {"$gte": ">=", "$lte": "<=", "$gt": ">", "$lt": "<", "$ne": "!="}.get(op, "=")
                clauses.append(f"{key} {sql_op} %s")
                params.append(op_val)
        else:
            clauses.append(f"{key} = %s")
            params.append(val)

    return clauses, params
```

---

### Step 5 — Update `chatbot/ingestion/indexer.py`

Only two changes: the import comment and the batch constant name (ChromaDB had a hard limit of 166; psycopg2 `execute_batch` has no such limit, but keep batching for memory safety).

```python
# BEFORE (line 1 docstring + constant)
"""ChromaDB indexer — upsert chunks with relationship metadata."""
CHROMA_MAX_BATCH = 100  # Stay well under ChromaDB's limit of 166

# AFTER
"""pgvector indexer — upsert chunks with relationship metadata."""
PG_MAX_BATCH = 500  # psycopg2 execute_batch page_size; larger = faster
```

Also update the for-loop variable:
```python
# BEFORE
for i in range(0, len(valid), CHROMA_MAX_BATCH):
    batch = valid[i: i + CHROMA_MAX_BATCH]

# AFTER
for i in range(0, len(valid), PG_MAX_BATCH):
    batch = valid[i: i + PG_MAX_BATCH]
```

The `collection.upsert(ids=..., embeddings=..., documents=..., metadatas=...)` call is identical — `PgVectorCollection.upsert()` accepts the same signature. No other changes needed in this file.

---

### Step 6 — Update `chatbot/rag/retriever.py`

The `collection.query()` call and `_parse_results()` are identical to ChromaDB's response shape (our adapter returns the same dict). The `where` dict syntax used in `_expand_with_context()` is also unchanged — the adapter translates it to SQL internally.

The only change needed is updating the module docstring and the error log message:

```python
# BEFORE (line 1 + log message)
"""Semantic retriever — ChromaDB search with child context expansion."""
        log.error(f"ChromaDB query failed: {e}")

# AFTER
"""Semantic retriever — pgvector search with child context expansion."""
        log.error(f"pgvector query failed: {e}")
```

No logic changes. The `where` dict passed in `_expand_with_context()` uses `{"$and": [...]}` syntax which `_build_where()` in the adapter handles.

---

### Step 7 — Update `chatbot/ingestion/pipeline.py`

Three changes:

**a) Swap the import:**
```python
# BEFORE
from chatbot.db.chroma_client import get_chroma_collection

# AFTER
from chatbot.db.pgvector_client import get_pgvector_collection
```

**b) Update the collection factory call:**
```python
# BEFORE
collection = get_chroma_collection(
    config.vector_store.persist_dir,
    config.vector_store.collection_name,
)

# AFTER
collection = get_pgvector_collection(
    config.vector_store.dsn,
    config.vector_store.table_name,
    config.vector_store.embedding_dim,
)
```

**c) Update the full-flush delete:**
```python
# BEFORE
collection.delete(where={"chunk_index": {"$gte": 0}})

# AFTER — pgvector adapter supports this syntax, but a plain DELETE is cleaner
collection.delete()  # deletes all rows; adapter handles None where → DELETE FROM table
```

The `_load_existing_hashes(collection)` function is unchanged — it calls `collection.get(include=["metadatas"])` and reads `meta.get("content_hash", "")`, which our adapter's `get()` method returns in the same shape.

---

### Step 8 — Update `chatbot/main.py`

```python
# BEFORE
from chatbot.db.chroma_client import get_chroma_collection

    # Initialize ChromaDB collection
    app.state.collection = get_chroma_collection(
        config.vector_store.persist_dir,
        config.vector_store.collection_name,
    )

# AFTER
from chatbot.db.pgvector_client import get_pgvector_collection

    # Initialize pgvector collection
    app.state.collection = get_pgvector_collection(
        config.vector_store.dsn,
        config.vector_store.table_name,
        config.vector_store.embedding_dim,
    )
```

---

### Step 9 — Update `chatbot/api/endpoints/admin.py`

```python
# BEFORE
from chatbot.db.chroma_client import clear_collection_cache, get_chroma_collection

# AFTER
from chatbot.db.pgvector_client import clear_collection_cache, get_pgvector_collection
```

The `/admin/stats` endpoint uses `request.app.state.collection` (set in `main.py`) and calls `collection.count()` — which `PgVectorCollection.count()` implements identically. The stat fields `collection_name` and `persist_dir` in the response will need updating:

```python
# BEFORE (in get_stats)
return {
    "collection_name": config.vector_store.collection_name,
    "doc_count": count,
    "persist_dir": config.vector_store.persist_dir,
}

# AFTER
return {
    "table_name": config.vector_store.table_name,
    "doc_count": count,
    "dsn": config.vector_store.dsn.split("@")[-1],  # host/db only, no credentials
}
```

> Note: This is an internal admin endpoint, not a public API contract, so the response shape change is acceptable.

---

### Step 10 — Update `docker-compose.yml`

Remove the `chromadb` service. Add a `postgres` service. Update `chatbot` service deps and env.

```yaml
# REMOVE this entire service block:
  chromadb:
    image: chromadb/chroma:latest
    container_name: technoai-chromadb
    ports:
      - "8001:8000"
    volumes:
      - chroma_data:/chroma/chroma
    restart: unless-stopped
    environment:
      - IS_PERSISTENT=TRUE
      - ANONYMIZED_TELEMETRY=FALSE
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/api/v1/heartbeat"]
      interval: 30s
      timeout: 10s
      retries: 3

# ADD this service:
  postgres:
    image: pgvector/pgvector:pg16
    container_name: technoai-postgres
    ports:
      - "5432:5432"
    volumes:
      - postgres_data:/var/lib/postgresql/data
    environment:
      - POSTGRES_USER=technoai
      - POSTGRES_PASSWORD=technoai
      - POSTGRES_DB=technoai
    restart: unless-stopped
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U technoai -d technoai"]
      interval: 10s
      timeout: 5s
      retries: 5
```

Update the `chatbot` service:

```yaml
# BEFORE (in chatbot service)
    environment:
      - OLLAMA_URL=http://ollama:11434
      - REDIS_URL=redis://redis:6379
      - CHROMA_PERSIST_DIR=data/vectorstore
      - MEMORY_BACKEND=redis
    depends_on:
      ollama:
        condition: service_healthy
      chromadb:
        condition: service_healthy
      redis:
        condition: service_healthy

# AFTER
    environment:
      - OLLAMA_URL=http://ollama:11434
      - REDIS_URL=redis://redis:6379
      - PGVECTOR_DSN=postgresql://technoai:technoai@postgres:5432/technoai
      - MEMORY_BACKEND=redis
    depends_on:
      ollama:
        condition: service_healthy
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
```

Update the `volumes` section:

```yaml
# BEFORE
volumes:
  ollama_data:
  chroma_data:
  redis_data:
  prometheus_data:
  grafana_data:

# AFTER
volumes:
  ollama_data:
  postgres_data:
  redis_data:
  prometheus_data:
  grafana_data:
```

---

### Step 11 — Update `chatbot/tests/test_retriever.py`

Replace the ChromaDB mock with a mock of `PgVectorCollection`:

```python
# BEFORE
from unittest.mock import AsyncMock, MagicMock, patch

def make_mock_collection(docs, metas, distances, ids):
    collection = MagicMock()
    collection.count.return_value = 10
    collection.query.return_value = {
        "documents": [docs],
        "metadatas": [metas],
        "distances": [distances],
        "ids": [ids],
    }
    return collection

# AFTER — shape is identical; just use MagicMock directly (no ChromaDB-specific behaviour)
from unittest.mock import AsyncMock, MagicMock

def make_mock_collection(docs, metas, distances, ids):
    collection = MagicMock()  # mock of PgVectorCollection
    collection.count.return_value = 10
    collection.query.return_value = {
        "documents": [docs],
        "metadatas": [metas],
        "distances": [distances],
        "ids": [ids],
    }
    return collection
```

The rest of the test file is unchanged — the mock response shape is identical.

---

### Step 12 — Data migration script

Create `scripts/migrate_chroma_to_pgvector.py` to port existing vectors without re-embedding:

```python
#!/usr/bin/env python3
"""
One-time migration: export vectors from ChromaDB and import into pgvector.

Usage:
    python scripts/migrate_chroma_to_pgvector.py \
        --chroma-dir data/vectorstore \
        --chroma-collection technossus_kb \
        --pg-dsn "postgresql://technoai:technoai@localhost:5432/technoai" \
        --table chunks \
        --dim 768
"""

import argparse
import sys

import chromadb
import psycopg2
import psycopg2.extras
from pgvector.psycopg2 import register_vector


META_COLS = [
    "url", "title", "page_type", "chunk_index", "heading_context",
    "content_hash", "parent_url", "relationship_type", "depth", "child_count",
]


def migrate(chroma_dir, chroma_collection, pg_dsn, table, dim, batch_size=500):
    print(f"Opening ChromaDB at {chroma_dir!r} collection={chroma_collection!r}")
    client = chromadb.PersistentClient(path=chroma_dir)
    col = client.get_collection(chroma_collection)
    total = col.count()
    print(f"Total ChromaDB chunks: {total}")

    conn = psycopg2.connect(pg_dsn)
    register_vector(conn)

    with conn.cursor() as cur:
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
        cur.execute(f"""
            CREATE TABLE IF NOT EXISTS {table} (
                id TEXT PRIMARY KEY,
                document TEXT NOT NULL DEFAULT '',
                embedding vector({dim}),
                url TEXT DEFAULT '', title TEXT DEFAULT '',
                page_type TEXT DEFAULT 'page', chunk_index INTEGER DEFAULT 0,
                heading_context TEXT DEFAULT '', content_hash TEXT DEFAULT '',
                parent_url TEXT DEFAULT '', relationship_type TEXT DEFAULT '',
                depth INTEGER DEFAULT 0, child_count INTEGER DEFAULT 0
            );
        """)
        conn.commit()

    cols = ["id", "document", "embedding"] + META_COLS
    placeholders = ", ".join(["%s"] * len(cols))
    conflict_set = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c != "id")
    upsert_sql = (
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders}) "
        f"ON CONFLICT (id) DO UPDATE SET {conflict_set};"
    )

    offset = 0
    migrated = 0

    while offset < total:
        result = col.get(
            limit=batch_size,
            offset=offset,
            include=["embeddings", "documents", "metadatas"],
        )
        ids = result["ids"]
        docs = result["documents"]
        embeddings = result["embeddings"]
        metadatas = result["metadatas"]

        if not ids:
            break

        rows = []
        for i, id_ in enumerate(ids):
            meta = metadatas[i] if metadatas else {}
            rows.append((
                id_,
                docs[i] if docs else "",
                embeddings[i] if embeddings else None,
                meta.get("url", ""),
                meta.get("title", ""),
                meta.get("page_type", "page"),
                int(meta.get("chunk_index", 0)),
                meta.get("heading_context", ""),
                meta.get("content_hash", ""),
                meta.get("parent_url", ""),
                meta.get("relationship_type", ""),
                int(meta.get("depth", 0)),
                int(meta.get("child_count", 0)),
            ))

        with conn.cursor() as cur:
            psycopg2.extras.execute_batch(cur, upsert_sql, rows, page_size=batch_size)
        conn.commit()

        migrated += len(ids)
        offset += batch_size
        print(f"Migrated {migrated}/{total} chunks...")

    # Build IVFFlat index after bulk load
    print("Building IVFFlat index...")
    with conn.cursor() as cur:
        cur.execute(f"""
            CREATE INDEX IF NOT EXISTS {table}_embedding_idx
            ON {table} USING ivfflat (embedding vector_cosine_ops)
            WITH (lists = 100);
        """)
    conn.commit()
    conn.close()
    print(f"Migration complete. {migrated} chunks in pgvector.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--chroma-dir", default="data/vectorstore")
    parser.add_argument("--chroma-collection", default="technossus_kb")
    parser.add_argument("--pg-dsn", default="postgresql://technoai:technoai@localhost:5432/technoai")
    parser.add_argument("--table", default="chunks")
    parser.add_argument("--dim", type=int, default=768)
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args()
    migrate(
        args.chroma_dir, args.chroma_collection,
        args.pg_dsn, args.table, args.dim, args.batch_size
    )
```

---

## 5. Execution Order

Run these steps in sequence. Do not skip validation between phases.

**Phase A — Infrastructure (no code changes yet)**
1. Pull `pgvector/pgvector:pg16` image locally
2. Start postgres: `docker compose up -d postgres`
3. Confirm `pg_isready` passes and the `vector` extension installs cleanly

**Phase B — Code changes (all local, no running services needed)**
4. Apply Steps 1–11 above (deps, config, new DB client, import swaps, docker-compose, tests)
5. Run existing tests: `pytest chatbot/tests/ -v` — all should pass (mocks are unchanged in shape)

**Phase C — Data migration**
6. With ChromaDB still running locally, run the migration script:
   ```bash
   python scripts/migrate_chroma_to_pgvector.py \
       --chroma-dir data/vectorstore \
       --chroma-collection technossus_kb \
       --pg-dsn "postgresql://technoai:technoai@localhost:5432/technoai"
   ```
7. Verify row count matches ChromaDB count
8. Run a spot-check query directly in psql to confirm embeddings are not null

**Phase D — Smoke test**
9. Start the chatbot service pointing at pgvector:
   ```bash
   PGVECTOR_DSN="postgresql://technoai:technoai@localhost:5432/technoai" \
   python -m chatbot.main
   ```
10. Fire a test query via `curl` or the frontend and confirm retrieval returns results
11. Hit `GET /admin/stats` with the admin token and confirm `doc_count` matches

**Phase E — Cutover**
12. Run `docker compose up -d` with the updated `docker-compose.yml`
13. Remove the `chromadb` volume: `docker volume rm technoai-v2_chroma_data`
14. Remove `chromadb==0.5.3` from `requirements.txt` (keep it only until the migration script has been run in all environments)

---

## 6. Index Tuning Notes

- **IVFFlat `lists` parameter:** Set to `sqrt(row_count)` as a rule of thumb. With ~10k chunks, `lists=100` is fine. With 100k+ chunks, use `lists=300–500`.
- **Recreate after full re-ingestion:** IVFFlat is a static index. After a full re-ingest (`/admin/ingest/flush`), drop and recreate the index for optimal recall:
  ```sql
  DROP INDEX IF EXISTS chunks_embedding_idx;
  CREATE INDEX chunks_embedding_idx ON chunks
      USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
  ```
- **HNSW alternative:** For better recall at higher memory cost, replace IVFFlat with HNSW (available in pgvector ≥ 0.5.0):
  ```sql
  CREATE INDEX chunks_embedding_idx ON chunks
      USING hnsw (embedding vector_cosine_ops)
      WITH (m = 16, ef_construction = 64);
  ```
  HNSW supports incremental inserts without rebuild, making it preferable for incremental ingestion mode.

---

## 7. Environment Variables Reference

| Old (ChromaDB) | New (pgvector) | Default |
|---|---|---|
| `CHROMA_PERSIST_DIR` | *(removed)* | — |
| `CHROMA_COLLECTION_NAME` | *(removed)* | — |
| — | `PGVECTOR_DSN` | `postgresql://technoai:technoai@localhost:5432/technoai` |
| — | `PGVECTOR_TABLE` | `chunks` |

All other env vars (`OLLAMA_URL`, `REDIS_URL`, `EMBEDDING_MODEL`, etc.) are unchanged.

---

## 8. Files Summary

| File | Action |
|---|---|
| `chatbot/db/chroma_client.py` | **Replace** with `pgvector_client.py` |
| `chatbot/db/pgvector_client.py` | **Create** (Step 4) |
| `chatbot/ingestion/indexer.py` | **Edit** — rename batch constant, update docstring |
| `chatbot/ingestion/pipeline.py` | **Edit** — swap import + 2 call sites |
| `chatbot/rag/retriever.py` | **Edit** — update docstring + 1 log message |
| `chatbot/main.py` | **Edit** — swap import + 1 call site |
| `chatbot/api/endpoints/admin.py` | **Edit** — swap import + stats response fields |
| `chatbot/config.py` | **Edit** — `VectorStoreConfig` fields + loader |
| `config/settings.yaml` | **Edit** — `vector_store` block |
| `docker-compose.yml` | **Edit** — remove chromadb, add postgres |
| `requirements.txt` | **Edit** — remove chromadb, add psycopg2-binary + pgvector |
| `chatbot/tests/test_retriever.py` | **Edit** — mock comment update (shape unchanged) |
| `scripts/migrate_chroma_to_pgvector.py` | **Create** (Step 12) |
