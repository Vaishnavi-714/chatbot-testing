"""Tests for service page classification and retrieval routing.

Validates that:
1. All six nested /services/<slug> pages are classified as service_detail.
2. The services_query retrieval filter includes service_detail.
3. _get_service_terms() derives keywords from pgvector titles, not a hardcoded list.
4. _is_broad_service_query() uses the dynamic terms.
5. Cache invalidation resets the service terms cache.
6. New site URL structure (nested paths) is classified correctly.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

import chatbot.rag.retriever as retriever_module
from chatbot.rag.retriever import (
    _INTENT_PAGE_TYPE_FILTERS,
    _SERVICE_OVERVIEW_FILTER,
    _get_service_terms,
    _invalidate_service_cache,
    _is_broad_service_query,
)
from crawler.extractors.metadata_extractor import _infer_page_type


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _collection_with_titles(*titles: str) -> MagicMock:
    """Build a mock collection whose .get() returns the given service titles."""
    col = MagicMock()
    col.get.return_value = {
        "metadatas": [
            {"page_type": "service_detail", "title": t} for t in titles
        ]
    }
    return col


def _empty_collection() -> MagicMock:
    col = MagicMock()
    col.get.return_value = {"metadatas": []}
    return col


# ---------------------------------------------------------------------------
# Metadata extractor — page_type classification
# ---------------------------------------------------------------------------

BASE = "https://victorious-sea-0ad9c3c0f.7.azurestaticapps.net"

@pytest.mark.parametrize("url,expected", [
    (f"{BASE}/services/ai-led-business-transformation",     "service_detail"),
    (f"{BASE}/services/cloud-consulting-&-support",         "service_detail"),
    (f"{BASE}/services/data-intelligence-&-analytics",      "service_detail"),
    (f"{BASE}/services/digital-experience-design",          "service_detail"),
    (f"{BASE}/services/product-engineering",                "service_detail"),
    (f"{BASE}/services/quality-engineering",                "service_detail"),
    (f"{BASE}/resources/insights/some-article",             "blog_post"),
    (f"{BASE}/resources/insights",                          "blog_index"),
    (f"{BASE}/industries/healthcare",                       "industry"),
    (f"{BASE}/industries/financial-services",               "industry"),
    (f"{BASE}/industries/hitech-saas",                      "industry"),
    (f"{BASE}/resources/case-studies/some-case",            "case_study"),
    (f"{BASE}/resources/case-studies",                      "case_studies_index"),
    (f"{BASE}/about-us",                                    "about"),
    (f"{BASE}/contact-us",                                  "contact"),
    (f"{BASE}/careers",                                     "careers_index"),
    (f"{BASE}/ai-studio",                                   "ai_studio"),
    (f"{BASE}/",                                            "homepage"),
])
def test_page_type_classification(url, expected):
    assert _infer_page_type(url) == expected, f"{url} → wrong page_type"


def test_service_detail_not_blog_post():
    assert _infer_page_type(f"{BASE}/services/ai-led-business-transformation") != "blog_post"


def test_ai_led_is_service_detail():
    assert _infer_page_type(f"{BASE}/services/ai-led-business-transformation") == "service_detail"


# ---------------------------------------------------------------------------
# Retrieval filter — service_overview must be present
# ---------------------------------------------------------------------------

def test_services_query_filter_includes_service_overview():
    f = _INTENT_PAGE_TYPE_FILTERS["services_query"]
    assert "service_overview" in f["page_type"]["$in"]


def test_services_query_filter_includes_service_detail():
    f = _INTENT_PAGE_TYPE_FILTERS["services_query"]
    assert "service_detail" in f["page_type"]["$in"]


def test_service_overview_filter_structure():
    assert _SERVICE_OVERVIEW_FILTER == {"page_type": {"$eq": "service_overview"}}


# ---------------------------------------------------------------------------
# _get_service_terms — dynamic keyword extraction from pgvector titles
# ---------------------------------------------------------------------------

async def test_service_terms_derived_from_titles():
    _invalidate_service_cache()
    col = _collection_with_titles(
        "Cloud Consulting & Support | Technossus CA",
        "Data Analytics Services | Technossus",
        "IoT Solutions | Technossus",
    )
    terms = await _get_service_terms(col)
    assert "cloud consulting support" in terms
    assert "data analytics" in terms
    # "IoT Solutions" → trailing " Solutions" stripped → "iot" (individual word still detectable)
    assert "iot" in terms


async def test_service_terms_strips_technossus_suffix():
    _invalidate_service_cache()
    col = _collection_with_titles("Software Testing Services | Technossus")
    terms = await _get_service_terms(col)
    assert "software testing" in terms
    assert "technossus" not in terms


async def test_service_terms_includes_individual_words():
    _invalidate_service_cache()
    col = _collection_with_titles("Product Engineering Studio | Technossus")
    terms = await _get_service_terms(col)
    assert "product" in terms
    assert "engineering" in terms
    assert "studio" in terms


async def test_service_terms_new_service_picked_up():
    """A service not in any hardcoded list is detected automatically."""
    _invalidate_service_cache()
    col = _collection_with_titles("Quantum Computing Services | Technossus")
    terms = await _get_service_terms(col)
    assert "quantum" in terms or "quantum computing" in terms


async def test_service_terms_deduplicates_titles():
    _invalidate_service_cache()
    col = _collection_with_titles(
        "Cloud Consulting & Support | Technossus",
        "Cloud Consulting & Support | Technossus",   # duplicate
    )
    terms = await _get_service_terms(col)
    assert "cloud consulting support" in terms


async def test_service_terms_cached_after_first_call():
    _invalidate_service_cache()
    col = _collection_with_titles("Cloud Consulting & Support | Technossus")
    await _get_service_terms(col)
    await _get_service_terms(col)
    assert col.get.call_count == 1   # second call uses cache


async def test_service_terms_empty_on_pgvector_error():
    _invalidate_service_cache()
    col = MagicMock()
    col.get.side_effect = Exception("connection closed")
    terms = await _get_service_terms(col)
    assert terms == frozenset()      # safe fallback — no crash


# ---------------------------------------------------------------------------
# _invalidate_service_cache
# ---------------------------------------------------------------------------

async def test_service_cache_invalidated():
    # Populate the cache
    _invalidate_service_cache()
    col = _collection_with_titles("Cloud Consulting & Support | Technossus")
    await _get_service_terms(col)
    assert retriever_module._service_terms_cache is not None

    _invalidate_service_cache()
    assert retriever_module._service_terms_cache is None


# ---------------------------------------------------------------------------
# _is_broad_service_query — dynamic detection via collection
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def reset_service_cache():
    _invalidate_service_cache()
    yield
    _invalidate_service_cache()


def _real_service_collection() -> MagicMock:
    return _collection_with_titles(
        "AI Led Business Transformation | Technossus",
        "Cloud Consulting & Support | Technossus CA",
        "Data Analytics Services | Technossus",
        "Digital Experience Design | Technossus",
        "Product Engineering Studio | Technossus",
        "Software Testing Services | Technossus",
    )


@pytest.mark.parametrize("query", [
    "What services does Technossus offer?",
    "Tell me about Technossus services",
    "What are your services?",
    "Services offered by Technossus",
    "What do you do?",
    "What kind of work does Technossus do?",
])
async def test_broad_service_queries_detected(query):
    col = _real_service_collection()
    assert await _is_broad_service_query(query, "services_query", col), f"Should be broad: {query!r}"


@pytest.mark.parametrize("query", [
    "Tell me about cloud consulting",
    "What is AI led business transformation?",
    "Do you offer software testing?",
    "What analytics services do you have?",
    "Tell me about digital experience design",
])
async def test_specific_service_queries_not_broad(query):
    col = _real_service_collection()
    assert not await _is_broad_service_query(query, "services_query", col), f"Should not be broad: {query!r}"


async def test_non_service_intent_never_broad():
    col = _real_service_collection()
    assert not await _is_broad_service_query("What services do you offer?", "company_info", col)
    assert not await _is_broad_service_query("What services do you offer?", "blog_query", col)


async def test_empty_service_terms_means_always_broad():
    """If pgvector has no service pages, broad fast-path is always active (safe fallback)."""
    col = _empty_collection()
    assert await _is_broad_service_query("Tell me about cloud consulting", "services_query", col)


# ---------------------------------------------------------------------------
# Integration — service overview fast-path fires for broad query
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_service_overview_fast_path_fires_for_broad_query():
    from chatbot.config import VectorStoreConfig
    from chatbot.rag.retriever import retrieve

    config = VectorStoreConfig(top_k_retrieval=10, min_retrieval_score=0.25)
    embedder = MagicMock()
    embedder.embed = AsyncMock(return_value=[0.1] * 10)

    _SERVICES = (
        "AI Led Business Transformation\nCloud Consulting & Support\n"
        "Data Intelligence & Analytics\nDigital Experience Design\n"
        "Product Engineering\nQuality Engineering"
    )
    _NEW_BASE = "https://victorious-sea-0ad9c3c0f.7.azurestaticapps.net"
    overview_chunk = {
        "documents": [[_SERVICES, _SERVICES]],
        "metadatas": [[
            {"url": f"{_NEW_BASE}/services/ai-led-business-transformation", "page_type": "service_overview", "title": "AI Led Business Transformation"},
            {"url": f"{_NEW_BASE}/services/cloud-consulting-&-support", "page_type": "service_overview", "title": "Cloud Consulting & Support"},
        ]],
        "distances": [[0.1, 0.12]],
        "ids": [["svc_overview_0", "svc_overview_1"]],
    }
    empty = {"documents": [[]], "metadatas": [[]], "distances": [[]], "ids": [[]]}

    collection = MagicMock()
    collection.count.return_value = 50

    def fake_query(**kwargs):
        where = kwargs.get("where", {})
        if where == {"page_type": {"$eq": "service_overview"}}:
            return overview_chunk
        return empty

    # .get() used by _get_service_terms — return empty so broad fast-path always fires
    collection.get.return_value = {"metadatas": []}
    collection.query = MagicMock(side_effect=fake_query)

    chunks = await retrieve(
        "What services does Technossus offer?",
        collection, embedder, config,
        intent="services_query",
    )

    assert len(chunks) >= 1
    assert chunks[0]["metadata"]["page_type"] == "service_overview"
    text = chunks[0]["document"]
    for service in [
        "AI Led Business Transformation",
        "Cloud Consulting & Support",
        "Data Intelligence & Analytics",
        "Digital Experience Design",
        "Product Engineering",
        "Quality Engineering",
    ]:
        assert service in text, f"Expected service not in overview chunk: {service!r}"
