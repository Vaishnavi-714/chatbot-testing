"""pgvector indexer — upsert chunks with relationship metadata."""

from __future__ import annotations

import asyncio
import logging
from typing import List

from chatbot.db.pgvector_client import run_db
from chatbot.models.ingestion import Chunk

log = logging.getLogger(__name__)


PG_MAX_BATCH = 500  # psycopg2 execute_batch page_size; larger = faster


async def index_chunks(chunks: List[Chunk], embeddings: List[List[float]], collection) -> int:
    """Upsert chunks into pgvector in batches. Returns number indexed."""
    if not chunks or not embeddings:
        return 0

    # Filter out empty embeddings
    valid = [(c, e) for c, e in zip(chunks, embeddings) if e]
    if not valid:
        return 0

    # Detect embedding dimension mismatches before attempting upsert
    dims = {len(e) for _, e in valid if e}
    if len(dims) > 1:
        log.error("Embedding dimension mismatch in batch: found dimensions %s — skipping batch", dims)
        return 0

    total = 0
    for i in range(0, len(valid), PG_MAX_BATCH):
        batch = valid[i: i + PG_MAX_BATCH]
        batch_chunks, batch_embeddings = zip(*batch)

        ids = [c.id for c in batch_chunks]
        documents = [c.text for c in batch_chunks]
        metadatas = [_serialize_metadata(c) for c in batch_chunks]

        try:
            await run_db(
                collection.upsert,
                ids=ids,
                embeddings=list(batch_embeddings),
                documents=documents,
                metadatas=metadatas,
            )
            total += len(batch_chunks)
            log.debug(f"Indexed batch of {len(batch_chunks)} chunks (total so far: {total})")
            # Yield to the event loop between batches
            await asyncio.sleep(0)
        except Exception as e:
            log.error(f"Indexing batch failed: {e}")

    return total


def _serialize_metadata(chunk: Chunk) -> dict:
    """Convert ChunkMetadata to a flat dict for pgvector upsert."""
    meta = chunk.metadata
    return {
        "url": meta.url or "",
        "title": meta.title or "",
        "page_type": meta.page_type or "page",
        "chunk_index": meta.chunk_index,
        "heading_context": meta.heading_context or "",
        "content_hash": meta.content_hash or "",
        "parent_url": meta.parent_url or "",
        "relationship_type": meta.relationship_type,
        "depth": meta.depth,
        "child_count": meta.child_count,
        "person_name": meta.person_name or "",
        "role_title": meta.role_title or "",
        "entity_type": meta.entity_type or "",
        "section_heading": meta.section_heading or "",
        "slug": meta.slug or "",
        "content_source": meta.content_source or "html_text",
        "order_index": meta.order_index,
        "parent_page_type": meta.parent_page_type or "",
    }
