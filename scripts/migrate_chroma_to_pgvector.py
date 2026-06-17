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
import os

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
    parser.add_argument("--pg-dsn", default=os.getenv("PGVECTOR_DSN", ""))
    parser.add_argument("--table", default="chunks")
    parser.add_argument("--dim", type=int, default=768)
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args()
    migrate(
        args.chroma_dir, args.chroma_collection,
        args.pg_dsn, args.table, args.dim, args.batch_size
    )
