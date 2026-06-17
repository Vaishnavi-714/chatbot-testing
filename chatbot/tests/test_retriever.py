"""Tests for the retriever (mocked PgVectorCollection)."""

from unittest.mock import AsyncMock, MagicMock
import pytest

from chatbot.config import VectorStoreConfig
from chatbot.rag.retriever import retrieve, _parse_results, _add_scores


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


def test_parse_results():
    results = {
        "documents": [["doc1", "doc2"]],
        "metadatas": [[{"url": "/a"}, {"url": "/b"}]],
        "distances": [[0.1, 0.3]],
        "ids": [["id1", "id2"]],
    }
    chunks = _parse_results(results)
    assert len(chunks) == 2
    assert chunks[0]["document"] == "doc1"


def test_add_scores():
    chunks = [{"distance": 0.2}, {"distance": 0.8}]
    scored = _add_scores(chunks)
    assert scored[0]["score"] == pytest.approx(0.8, abs=0.01)
    assert scored[1]["score"] == pytest.approx(0.2, abs=0.01)


@pytest.mark.asyncio
async def test_retrieve_returns_chunks():
    config = VectorStoreConfig(top_k_retrieval=5, min_retrieval_score=0.5)
    collection = make_mock_collection(
        ["chunk text"], [{"url": "/services", "relationship_type": "parent"}], [0.2], ["id1"]
    )

    embedder = MagicMock()
    embedder.embed = AsyncMock(return_value=[0.1, 0.2, 0.3])

    chunks = await retrieve("What services?", collection, embedder, config)
    assert len(chunks) > 0
    assert chunks[0]["document"] == "chunk text"


@pytest.mark.asyncio
async def test_retrieve_empty_embedding_returns_empty():
    config = VectorStoreConfig()
    collection = MagicMock()
    embedder = MagicMock()
    embedder.embed = AsyncMock(return_value=None)

    chunks = await retrieve("query", collection, embedder, config)
    assert chunks == []
