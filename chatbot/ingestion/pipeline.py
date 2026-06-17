"""RAG ingestion pipeline — reads pages_enriched.jsonl and indexes into pgvector.

CLI usage:
    python -m chatbot.ingestion.pipeline --mode full
    python -m chatbot.ingestion.pipeline --mode incremental
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Optional

from chatbot.config import load_config
from chatbot.db.pgvector_client import get_pgvector_collection, run_db
from chatbot.ingestion.chunker import chunk_enriched_document
from chatbot.ingestion.embedder import Embedder
from chatbot.ingestion.indexer import index_chunks

log = logging.getLogger(__name__)


async def run_pipeline(mode: str = "full", config_path: Optional[str] = None) -> dict:
    """Run the ingestion pipeline. Returns stats dict."""
    config = load_config(config_path)
    logging.basicConfig(level=getattr(logging, config.log_level.upper(), logging.INFO))

    enriched_path = Path(config.crawled_data_dir) / "pages_enriched.jsonl"
    if not enriched_path.exists():
        log.error(f"pages_enriched.jsonl not found at {enriched_path}")
        return {"error": "pages_enriched.jsonl not found"}

    collection = get_pgvector_collection(
        config.vector_store.dsn,
        config.vector_store.table_name,
        config.vector_store.embedding_dim,
    )

    if mode == "full":
        log.info("Full ingestion: clearing existing collection...")
        await run_db(collection.delete)

    embedder = Embedder(config=config.embedding)

    # Load existing content hashes (incremental mode)
    existing_hashes: set[str] = set()
    if mode == "incremental":
        existing_hashes = await _load_existing_hashes(collection)
        log.info(f"Incremental mode: {len(existing_hashes)} docs already indexed")

    total_docs = 0
    total_chunks = 0
    total_indexed = 0
    skipped = 0
    zero_chunk_pages: list = []
    page_type_counts: dict = {}

    with open(enriched_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                doc = json.loads(line)
                content_hash = doc.get("content_hash", "")
                doc_url = doc.get("url", "")
                doc_page_type = doc.get("metadata", {}).get("page_type", "page")

                if mode == "incremental" and content_hash in existing_hashes:
                    skipped += 1
                    continue

                chunks = chunk_enriched_document(doc, config.chunking)
                if not chunks:
                    zero_chunk_pages.append({"url": doc_url, "page_type": doc_page_type})
                    log.warning("ZERO_CHUNKS url=%s page_type=%s", doc_url, doc_page_type)
                    continue

                texts = [c.embed_text or c.text for c in chunks]
                embeddings = await embedder.embed_batch(texts)
                indexed = await index_chunks(chunks, embeddings, collection)

                total_docs += 1
                total_chunks += len(chunks)
                total_indexed += indexed
                page_type_counts[doc_page_type] = page_type_counts.get(doc_page_type, 0) + 1

                if total_docs % 10 == 0:
                    log.info(f"Processed {total_docs} docs, {total_indexed} chunks indexed")

                # Yield control to the event loop so status/health endpoints stay responsive
                await asyncio.sleep(0)

            except Exception as e:
                log.error(f"Failed to process doc: {e}")
                continue

    if zero_chunk_pages:
        log.warning(
            "INGESTION_SUMMARY zero_chunk_pages=%d urls=%s",
            len(zero_chunk_pages),
            [p["url"] for p in zero_chunk_pages[:10]],
        )

    # Invalidate all module-level caches so next query uses freshly indexed data
    try:
        from chatbot.rag.retriever import _invalidate_leadership_cache, _invalidate_service_cache
        _invalidate_leadership_cache()
        _invalidate_service_cache()
    except Exception:
        pass

    # Promote the crawl's staged site_metadata.pending.json (route map, intent
    # filters, nav terms — all derived from the crawl) to the canonical path
    # only now that its content has actually been ingested. Until this point
    # SiteMetadataRegistry keeps serving whatever was promoted by the last
    # *successful* ingestion, so a crawled-but-not-yet-ingested site can never
    # leak into live nav links, intent filters, or citations.
    try:
        canonical_path = Path(os.getenv("SITE_METADATA_PATH", "data/crawled/site_metadata.json"))
        pending_path = canonical_path.with_name(
            canonical_path.stem + ".pending" + canonical_path.suffix
        )
        if pending_path.exists():
            pending_path.replace(canonical_path)
            log.info("Promoted %s -> %s after successful ingestion", pending_path, canonical_path)
    except Exception as exc:
        log.warning("Failed to promote pending site metadata: %s", exc)

    try:
        from chatbot.site_metadata_registry import SiteMetadataRegistry
        SiteMetadataRegistry.reload()
    except Exception:
        pass

    # Invalidate nav terms cache so next crawl picks up registry changes
    try:
        from crawler.extractors.content_extractor import _invalidate_nav_terms_cache
        _invalidate_nav_terms_cache()
    except Exception:
        pass

    # Invalidate persona cache so system prompt picks up new company name
    try:
        import chatbot.conversation.persona as _persona
        _persona._company_context_cache = None
        _persona._design_cache = None
    except Exception:
        pass

    stats = {
        "mode": mode,
        "total_docs": total_docs,
        "total_chunks": total_chunks,
        "total_indexed": total_indexed,
        "skipped": skipped,
        "zero_chunk_pages": len(zero_chunk_pages),
        "page_type_counts": page_type_counts,
        "collection_count": await run_db(collection.count),
    }
    log.info("Ingestion complete: %s", stats)
    return stats


async def reingest_url(url: str, config_path: Optional[str] = None) -> dict:
    """Delete all chunks for a single URL from pgvector and re-ingest from pages_enriched.jsonl.

    Used by scripts/recrawl_page.py to refresh a single page without a full pipeline run.
    """
    config = load_config(config_path)
    enriched_path = Path(config.crawled_data_dir) / "pages_enriched.jsonl"

    collection = get_pgvector_collection(
        config.vector_store.dsn,
        config.vector_store.table_name,
        config.vector_store.embedding_dim,
    )

    # Delete existing chunks for this URL
    try:
        await run_db(collection.delete, where={"url": {"$eq": url}})
        log.info("Deleted existing chunks for %s", url)
    except Exception as exc:
        log.warning("Could not delete existing chunks for %s: %s", url, exc)

    # Also delete parent-url linked children
    try:
        await run_db(collection.delete, where={"parent_url": {"$eq": url}})
    except Exception:
        pass

    # Find the document in pages_enriched.jsonl and ingest it
    if not enriched_path.exists():
        return {"error": "pages_enriched.jsonl not found"}

    embedder = Embedder(config=config.embedding)
    indexed = 0

    with open(enriched_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                doc = json.loads(line)
                if doc.get("url") != url:
                    continue
                chunks = chunk_enriched_document(doc, config.chunking)
                if not chunks:
                    log.warning("No chunks produced for %s", url)
                    break
                texts = [c.embed_text or c.text for c in chunks]
                embeddings = await embedder.embed_batch(texts)
                indexed = await index_chunks(chunks, embeddings, collection)
                log.info("Re-ingested %d chunks for %s", indexed, url)
                break
            except Exception as exc:
                log.error("Failed to re-ingest %s: %s", url, exc)
                return {"error": str(exc)}

    if indexed == 0:
        log.warning("URL %s not found in pages_enriched.jsonl or produced no chunks", url)

    # Invalidate caches
    try:
        from chatbot.rag.retriever import _invalidate_leadership_cache, _invalidate_service_cache
        _invalidate_leadership_cache()
        _invalidate_service_cache()
    except Exception:
        pass

    return {"url": url, "indexed": indexed}


async def _load_existing_hashes(collection) -> set[str]:
    try:
        results = await run_db(collection.get, include=["metadatas"])
        hashes = set()
        for meta in results.get("metadatas", []):
            h = meta.get("content_hash", "")
            if h:
                hashes.add(h)
        return hashes
    except Exception:
        return set()


def main():
    parser = argparse.ArgumentParser(description="Techno-AI RAG ingestion pipeline")
    parser.add_argument("--mode", choices=["full", "incremental"], default="full")
    parser.add_argument("--config", default=None)
    args = parser.parse_args()

    asyncio.run(run_pipeline(mode=args.mode, config_path=args.config))


if __name__ == "__main__":
    main()
