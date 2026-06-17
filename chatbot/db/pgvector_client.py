"""pgvector client — drop-in replacement for chroma_client.py.

Exposes get_pgvector_collection() and PgVectorCollection, which mirror
the ChromaDB collection interface used by indexer.py and retriever.py.
"""

from __future__ import annotations

import asyncio
import functools
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional

import psycopg2
import psycopg2.extras
import psycopg2.pool
from pgvector.psycopg2 import register_vector

log = logging.getLogger(__name__)

_collection_cache: dict = {}
_pools: dict = {}
_POOL_MIN, _POOL_MAX = 2, 10

# PgVectorCollection wraps ONE shared psycopg2 connection per worker process
# (see get_pgvector_collection's caching below). psycopg2 connections are not
# safe for concurrent use from multiple threads, so this executor is
# deliberately single-worker: it preserves the existing serialized-access
# guarantee (only one DB call in flight at a time) while moving the blocking
# call off the asyncio event loop so other coroutines — including health
# checks — keep running while a query is in flight. This mirrors the pattern
# already used for the reranker's CPU-bound inference (chatbot/rag/reranker.py).
_DB_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pgvector-db")


async def run_db(func, *args, **kwargs):
    """Run a blocking PgVectorCollection call off the event loop.

    This only changes *where* func(*args, **kwargs) executes — not what it
    does, what it's called with, or what it returns.
    """
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_DB_EXECUTOR, functools.partial(func, *args, **kwargs))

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
    child_count       INTEGER DEFAULT 0,
    person_name       TEXT DEFAULT '',
    role_title        TEXT DEFAULT '',
    entity_type       TEXT DEFAULT ''
);
"""

_ALTER_ADD_PERSON_COLS = [
    "ALTER TABLE {table} ADD COLUMN IF NOT EXISTS person_name TEXT DEFAULT '';",
    "ALTER TABLE {table} ADD COLUMN IF NOT EXISTS role_title  TEXT DEFAULT '';",
    "ALTER TABLE {table} ADD COLUMN IF NOT EXISTS entity_type TEXT DEFAULT '';",
]

_CREATE_INDEX = """
CREATE INDEX IF NOT EXISTS {table}_embedding_idx
    ON {table}
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = {lists});
"""

_META_COLS = [
    "url", "title", "page_type", "chunk_index", "heading_context",
    "content_hash", "parent_url", "relationship_type", "depth", "child_count",
    "person_name", "role_title", "entity_type",
]


def _get_or_create_pool(dsn: str) -> psycopg2.pool.ThreadedConnectionPool:
    """Return (or create) a ThreadedConnectionPool for the given DSN."""
    if dsn not in _pools:
        _pools[dsn] = psycopg2.pool.ThreadedConnectionPool(
            _POOL_MIN, _POOL_MAX, dsn, connect_timeout=10
        )
        log.info("Created pgvector connection pool (min=%d, max=%d)", _POOL_MIN, _POOL_MAX)
    return _pools[dsn]


def get_pgvector_collection(dsn: str, table_name: str, embedding_dim: int = 1536) -> "PgVectorCollection":
    """Return (or create) a PgVectorCollection. Cached after first call."""
    cache_key = f"{dsn}::{table_name}"
    if cache_key in _collection_cache:
        return _collection_cache[cache_key]

    try:
        pool = _get_or_create_pool(dsn)
        conn = pool.getconn()
        _prepare_connection(conn)
        _init_schema(conn, table_name, embedding_dim)
        collection = PgVectorCollection(conn=conn, dsn=dsn, table=table_name, dim=embedding_dim, pool=pool)
        _collection_cache[cache_key] = collection
        log.info(f"pgvector collection '{table_name}' ready")
        return collection

    except Exception as e:
        log.error(f"Failed to initialize pgvector: {e}")
        raise


def _new_connection(dsn: str):
    """Open a fresh psycopg2 connection and register the vector type."""
    conn = psycopg2.connect(dsn, connect_timeout=10)
    conn.autocommit = False
    _prepare_connection(conn)
    return conn


def _prepare_connection(conn) -> None:
    """Ensure pgvector exists, then register its psycopg2 type adapter."""
    _ensure_vector_extension(conn)
    register_vector(conn)


def _ensure_vector_extension(conn) -> None:
    """Create pgvector before registering its psycopg2 type adapter."""
    try:
        with conn.cursor() as cur:
            cur.execute(_CREATE_EXTENSION)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        raise RuntimeError(
            "pgvector extension is not available or cannot be created. "
            "Install pgvector on the PostgreSQL server and ensure this database "
            "user can run CREATE EXTENSION vector."
        ) from exc


def _init_schema(conn, table_name: str, embedding_dim: int) -> None:
    """Create table, run migrations, and create the IVFFlat index."""
    with conn.cursor() as cur:
        cur.execute(_CREATE_TABLE.format(table=table_name, dim=embedding_dim))
        for alter_sql in _ALTER_ADD_PERSON_COLS:
            try:
                cur.execute(alter_sql.format(table=table_name))
            except Exception:
                conn.rollback()
        try:
            cur.execute(f"SELECT COUNT(*) FROM {table_name};")
            row_count = cur.fetchone()[0]
            lists = max(1, min(100, int(row_count ** 0.5))) if row_count >= 10 else 1
            cur.execute(_CREATE_INDEX.format(table=table_name, lists=lists))
        except Exception:
            conn.rollback()
        conn.commit()


def clear_collection_cache():
    """Return all cached connections to their pools and close all pools."""
    for col in _collection_cache.values():
        try:
            if col._pool:
                col._pool.putconn(col._conn)
            else:
                col._conn.close()
        except Exception:
            pass
    _collection_cache.clear()
    for pool in _pools.values():
        try:
            pool.closeall()
        except Exception:
            pass
    _pools.clear()


class PgVectorCollection:
    """Wraps a psycopg2 connection and exposes ChromaDB-compatible methods."""

    def __init__(self, conn, dsn: str, table: str, dim: int, pool=None):
        self._conn = conn
        self._dsn = dsn
        self._table = table
        self._dim = dim
        self._pool = pool

    # ------------------------------------------------------------------
    # Connection health
    # ------------------------------------------------------------------

    def _ensure_connected(self) -> None:
        """Reconnect if the PostgreSQL connection has been closed.

        psycopg2's ``connection.closed`` is 0 when open, non-zero when
        closed.  We also run a cheap ``SELECT 1`` to detect connections
        that are open at the socket level but have lost server-side state
        (e.g. after a PgBouncer timeout or PostgreSQL restart).
        """
        if self._conn.closed != 0:
            log.warning("pgvector connection closed — reconnecting")
            if self._pool:
                self._conn = self._pool.getconn()
                _prepare_connection(self._conn)
            else:
                self._conn = _new_connection(self._dsn)
            return
        try:
            with self._conn.cursor() as cur:
                cur.execute("SELECT 1;")
        except Exception:
            log.warning("pgvector connection stale — reconnecting")
            try:
                if self._pool:
                    self._pool.putconn(self._conn, close=True)
                else:
                    self._conn.close()
            except Exception:
                pass
            if self._pool:
                self._conn = self._pool.getconn()
                _prepare_connection(self._conn)
            else:
                self._conn = _new_connection(self._dsn)

    def count(self) -> int:
        self._ensure_connected()
        with self._conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM {self._table};")
            return cur.fetchone()[0]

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

        self._ensure_connected()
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
                meta.get("person_name", ""),
                meta.get("role_title", ""),
                meta.get("entity_type", ""),
            )
            rows.append(row)

        try:
            with self._conn.cursor() as cur:
                psycopg2.extras.execute_batch(cur, sql, rows, page_size=100)
            self._conn.commit()
        except Exception as e:
            self._conn.rollback()
            raise RuntimeError(f"pgvector upsert failed: {e}") from e

    def query(
        self,
        query_embeddings: List[List[float]],
        n_results: int = 10,
        include: Optional[List[str]] = None,
        where: Optional[dict] = None,
    ) -> dict:
        """Return a dict shaped like ChromaDB query results."""
        self._ensure_connected()
        if not query_embeddings:
            return {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}

        query_vec = query_embeddings[0]
        where_clause, where_params = _build_where(where)

        sql = f"""
            SELECT id, document{_meta_select()},
                   (embedding <=> %s::vector) AS distance
            FROM {self._table}
            {where_clause}
            ORDER BY embedding <=> %s::vector
            LIMIT %s;
        """
        params = [query_vec] + where_params + [query_vec, n_results]

        try:
            with self._conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
                cur.execute("SET LOCAL ivfflat.probes = 5;")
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

    def delete(self, where: Optional[dict] = None) -> None:
        self._ensure_connected()
        if where is None:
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

    def get(
        self,
        where: Optional[dict] = None,
        include: Optional[List[str]] = None,
    ) -> dict:
        self._ensure_connected()
        where_clause, where_params = _build_where(where)
        sql = f"SELECT id, document{_meta_select()} FROM {self._table} {where_clause};"
        try:
            with self._conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
                cur.execute(sql, where_params)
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

    def fetch_context_chunks(
        self,
        parent_urls: List[str],
        child_parent_urls: List[str],
        query_vec: List[float],
    ) -> List[dict]:
        """Bulk-fetch context expansion chunks in a single SQL query.

        Replaces the N+1 per-chunk ``collection.query()`` loop in
        ``_expand_with_context()``.

        * ``parent_urls``       — urls of retrieved parent chunks; fetches their
                                  children (WHERE parent_url = ANY(...) AND
                                  relationship_type = 'child').
        * ``child_parent_urls`` — parent_urls of retrieved child chunks; fetches
                                  the parent (WHERE url = ANY(...) AND
                                  relationship_type = 'parent').
        * ``query_vec``         — query embedding used to compute cosine distance
                                  for each returned chunk (preserves score semantics).

        Returns a list of chunk dicts with ``id``, ``document``, ``metadata``,
        and ``distance`` fields — identical shape to what ``_parse_results``
        produces, ready for ``_add_scores()``.
        """
        if not parent_urls and not child_parent_urls:
            return []

        self._ensure_connected()

        conditions: List[str] = []
        # Parameters are collected in the order they appear in the SQL string:
        # 1. query_vec  (for the distance expression in SELECT)
        # 2. parent_urls array  (first WHERE condition, if present)
        # 3. child_parent_urls array  (second WHERE condition, if present)
        where_params: List = []

        if parent_urls:
            conditions.append(
                "(parent_url = ANY(%s::text[]) AND relationship_type = 'child')"
            )
            where_params.append(parent_urls)

        if child_parent_urls:
            conditions.append(
                "(url = ANY(%s::text[]) AND relationship_type = 'parent')"
            )
            where_params.append(child_parent_urls)

        where_clause = "WHERE " + " OR ".join(conditions)

        sql = f"""
            SELECT id, document{_meta_select()},
                   (embedding <=> %s::vector) AS distance
            FROM {self._table}
            {where_clause};
        """
        # query_vec appears first in SELECT, then the where_params follow.
        all_params = [query_vec] + where_params

        try:
            with self._conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
                cur.execute(sql, all_params)
                rows = cur.fetchall()
        except Exception as e:
            self._conn.rollback()
            raise RuntimeError(f"pgvector bulk context fetch failed: {e}") from e

        chunks: List[dict] = []
        for row in rows:
            chunks.append({
                "id": row["id"],
                "document": row["document"],
                "metadata": {c: row[c] for c in _META_COLS},
                "distance": float(row["distance"]),
            })
        return chunks


def _meta_select() -> str:
    return ", " + ", ".join(_META_COLS)


def _build_where(where: Optional[dict]) -> tuple:
    if not where:
        return "", []

    clauses, params = _parse_filter(where)
    if not clauses:
        return "", []
    return "WHERE " + " AND ".join(clauses), params


def _parse_filter(f: dict) -> tuple:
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
            continue
        if isinstance(val, dict):
            for op, op_val in val.items():
                if op == "$in":
                    if isinstance(op_val, (list, tuple)) and op_val:
                        placeholders = ", ".join(["%s"] * len(op_val))
                        clauses.append(f"{key} IN ({placeholders})")
                        params.extend(op_val)
                elif op == "$eq":
                    clauses.append(f"{key} = %s")
                    params.append(op_val)
                else:
                    sql_op = {
                        "$gte": ">=", "$lte": "<=", "$gt": ">",
                        "$lt": "<", "$ne": "!=", "$like": "LIKE",
                    }.get(op, "=")
                    clauses.append(f"{key} {sql_op} %s")
                    params.append(op_val)
        else:
            clauses.append(f"{key} = %s")
            params.append(val)

    return clauses, params
