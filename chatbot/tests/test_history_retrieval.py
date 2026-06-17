"""
RAG retrieval test — history query should surface OCR chunks from the vector store.
Requires: a populated pgvector collection with OCR-enriched about-us chunks.
Run with: pytest chatbot/tests/test_history_retrieval.py -v -m integration
"""

from __future__ import annotations

import pytest


@pytest.mark.integration
@pytest.mark.asyncio
async def test_history_query_retrieves_ocr_content(collection, embedder):
    """'history of Technossus' query must surface at least one OCR chunk."""
    from chatbot.rag import retriever
    from chatbot.config import VectorStoreConfig

    config = VectorStoreConfig()
    chunks = await retriever.retrieve(
        "What is the history of Technossus?", collection, embedder, config
    )
    ocr_chunks = [
        c for c in chunks
        if c.get("metadata", {}).get("content_source") == "image_ocr"
    ]
    assert len(ocr_chunks) >= 1, (
        "Expected at least one OCR chunk for 'history of Technossus' query. "
        "Re-crawl with ocr_enabled: true and re-ingest before running this test."
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_history_chunk_has_section_heading(collection, embedder):
    """OCR chunks retrieved for history queries must have section_heading metadata."""
    from chatbot.rag import retriever
    from chatbot.config import VectorStoreConfig

    config = VectorStoreConfig()
    chunks = await retriever.retrieve(
        "When was Technossus founded?", collection, embedder, config
    )
    for chunk in chunks:
        meta = chunk.get("metadata", {})
        if meta.get("content_source") == "image_ocr":
            assert meta.get("section_heading") is not None, (
                "OCR chunk must have a section_heading field set"
            )
            return
