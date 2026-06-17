"""Semantic retriever — pgvector search with intent-based page-type filtering and child context expansion."""

from __future__ import annotations

import logging
import time
from typing import List, Optional

from chatbot.config import VectorStoreConfig
from chatbot.db.pgvector_client import run_db

# Performance metrics — imported lazily so tests without prometheus_client still work.
try:
    from chatbot.utils.metrics import (
        pgvector_ann_latency_ms,
        retrieval_expansion_latency_ms,
        retrieval_expansion_chunks_added,
        retrieval_total_latency_ms,
    )
    _METRICS_AVAILABLE = True
except Exception:  # pragma: no cover
    _METRICS_AVAILABLE = False

log = logging.getLogger(__name__)

# Module-level caches — populated lazily, invalidated after each ingestion run.
_leadership_names_cache: Optional[frozenset] = None
_service_terms_cache: Optional[frozenset] = None


def _get_intent_filters() -> dict:
    """Return intent → page_type filter dict from SiteMetadataRegistry.

    Falls back to an empty dict when no crawl has run yet, causing all intents
    to use unfiltered ANN search — a safe, correct default for any new site.
    """
    try:
        from chatbot.site_metadata_registry import SiteMetadataRegistry
        registry = SiteMetadataRegistry.get_instance()
        if registry and not registry.is_empty():
            return registry.get_intent_filters()
    except Exception:
        pass
    return {}

# Static intent → page_type filter map (mirrors _INTENT_TYPE_FILTERS in answerability.py).
# Used by tests and as a reference; the live retriever uses _get_intent_filters() which
# reads from SiteMetadataRegistry (populated after each crawl).
_INTENT_PAGE_TYPE_FILTERS: dict = {
    "services_query":    {"page_type": {"$in": ["service_overview", "service_detail", "service", "services_index"]}},
    "ai_capabilities":   {"page_type": {"$in": ["ai_studio", "service_overview", "service_detail"]}},
    "ai_studio_query":   {"page_type": {"$in": ["ai_studio"]}},
    "accelerator_query": {"page_type": {"$in": ["accelerator", "use_case"]}},
    "industries_query":  {"page_type": {"$in": ["industry", "industries_index"]}},
    "case_studies":      {"page_type": {"$in": ["case_study", "case_studies_index"]}},
    "careers_query":     {"page_type": {"$in": ["careers_index", "job_listing"]}},
    "blog_query":        {"page_type": {"$in": ["blog_post", "blog_index"]}},
    "mission_vision":    {"page_type": {"$in": ["about", "homepage"]}},
    "company_info":      {"page_type": {"$in": ["contact", "about", "homepage"]}},
    "leadership_query":  {"page_type": {"$in": ["about", "leadership"]}},
}

# Filter used when the query is broad (no specific service named) — prioritises the
# overview page so the LLM gets a clean list of all services before detail pages.
_SERVICE_OVERVIEW_FILTER = {"page_type": {"$eq": "service_overview"}}

MIN_FILTERED_RESULTS = 2

_BLOG_KEYWORDS = {"blog", "article", "post", "published", "wrote"}


async def _get_leadership_names(collection) -> frozenset:
    """Return all person names stored as entity chunks in the vector store.

    Results are cached per-process.  The cache is invalidated by calling
    _invalidate_leadership_cache() (e.g. at the end of an ingestion run).
    No hardcoded names — the source of truth is the embeddings index.
    """
    global _leadership_names_cache
    if _leadership_names_cache is not None:
        return _leadership_names_cache
    try:
        results = await run_db(
            collection.get,
            where={"$and": [
                {"relationship_type": {"$eq": "entity"}},
                {"entity_type": {"$eq": "person"}},
            ]},
            include=["metadatas"],
        )
        names = frozenset(
            m.get("person_name", "")
            for m in (results.get("metadatas") or [])
            if m.get("person_name")
        )
        _leadership_names_cache = names
        log.debug("Leadership names loaded from vector store: %d name(s)", len(names))
    except Exception as exc:
        log.warning(
            "Could not load leadership names from vector store: %s — person fast-path disabled",
            exc,
        )
        _leadership_names_cache = frozenset()
    return _leadership_names_cache


def _invalidate_leadership_cache() -> None:
    """Invalidate the cached leadership name list."""
    global _leadership_names_cache
    _leadership_names_cache = None


async def _get_service_terms(collection) -> frozenset:
    """Return normalised keyword terms derived from service page titles in pgvector.

    Replaces the old hardcoded _SPECIFIC_SERVICE_TERMS set so that new, renamed,
    or removed services are picked up automatically after re-ingestion.
    Results are cached per-process; call _invalidate_service_cache() to reset.

    Fallback: if pgvector is unreachable, returns an empty frozenset — the
    broad-service fast-path then always fires (safer than a crash or wrong answer).
    """
    global _service_terms_cache
    if _service_terms_cache is not None:
        return _service_terms_cache

    try:
        results = await run_db(
            collection.get,
            where={"page_type": {"$in": ["service_detail", "service_overview"]}},
            include=["metadatas"],
        )
        metas = results.get("metadatas") or []

        terms: set[str] = set()
        seen_titles: set[str] = set()

        for meta in metas:
            raw_title = meta.get("title", "")
            if not raw_title:
                continue

            # Strip " | Technossus ..." company suffix
            title = raw_title.split("|")[0].strip()
            if title in seen_titles:
                continue
            seen_titles.add(title)

            # Strip generic trailing words that add noise without aiding matching
            for suffix in (" Services", " Solutions", " Platform", " Consulting"):
                if title.endswith(suffix):
                    title = title[: -len(suffix)]

            # Normalise: lowercase, remove punctuation, collapse whitespace
            normalised = title.lower()
            for ch in "&,-":
                normalised = normalised.replace(ch, " ")
            normalised = " ".join(normalised.split())

            if normalised:
                terms.add(normalised)                      # full phrase
                for word in normalised.split():
                    if len(word) >= 4:
                        terms.add(word)                    # individual meaningful words

        _service_terms_cache = frozenset(terms)
        log.debug(
            "Service terms loaded from pgvector: %d term(s) from %d title(s)",
            len(_service_terms_cache), len(seen_titles),
        )

    except Exception as exc:
        log.warning(
            "Could not load service terms from pgvector: %s — broad service fast-path always active",
            exc,
        )
        _service_terms_cache = frozenset()

    return _service_terms_cache


def _invalidate_service_cache() -> None:
    """Invalidate the cached service term set.

    Call this at the end of an ingestion run alongside _invalidate_leadership_cache()
    so the next query picks up any new or renamed service pages.
    """
    global _service_terms_cache
    _service_terms_cache = None


async def _detect_person_name(query: str, collection) -> Optional[str]:
    """Return the leadership member name found in the query, or None.

    Names are resolved dynamically from the vector store — no hardcoded list.
    """
    query_lower = query.lower()
    for name in await _get_leadership_names(collection):
        if name.lower() in query_lower:
            return name
    return None


def _is_blog_query(query: str, intent: str) -> bool:
    """True when the query is clearly about the blog section."""
    return intent == "blog_query" or any(kw in query.lower() for kw in _BLOG_KEYWORDS)


async def _is_broad_service_query(query: str, intent: str, collection) -> bool:
    """True when the query asks about the full service portfolio, not a specific service.

    Service term detection is driven by page titles in pgvector — no hardcoded list.
    For broad queries we try the service_overview page first so the LLM receives the
    canonical service list before any detail-page content.
    """
    if intent != "services_query":
        return False
    q = query.lower()
    terms = await _get_service_terms(collection)
    return not any(term in q for term in terms)


async def retrieve(
    query: str,
    collection,
    embedder,
    config: VectorStoreConfig,
    intent: str = "",
) -> List[dict]:
    """Embed query, run ANN search with optional intent-based filtering, expand with child context."""
    _t_start = time.perf_counter()

    embed_t0 = time.perf_counter()
    query_embedding = await embedder.embed(query)
    embed_ms = (time.perf_counter() - embed_t0) * 1000
    if not query_embedding:
        return []

    # Blog fast-path: filter to page_type='blog_post' so blog queries get actual
    # article chunks, not pagination or archive pages.
    if _is_blog_query(query, intent):
        try:
            _ann_t0 = time.perf_counter()
            _blog_count = await run_db(collection.count)
            blog_results = await run_db(
                collection.query,
                query_embeddings=[query_embedding],
                n_results=min(config.top_k_retrieval, _blog_count or 1),
                where={"page_type": {"$in": ["blog_post", "blog_index"]}},
                include=["documents", "metadatas", "distances"],
            )
            blog_chunks = _add_scores(_parse_results(blog_results))
            if blog_chunks:
                log.debug(
                    "Blog fast-path: %d chunk(s) matched  embed=%.1fms ann=%.1fms",
                    len(blog_chunks), embed_ms,
                    (time.perf_counter() - _ann_t0) * 1000,
                )
                return blog_chunks
        except Exception as e:
            log.warning("Blog filter failed: %s — falling back to ANN search", e)

    # Service overview fast-path: for broad "what services do you offer?" queries,
    # retrieve the overview page first so the LLM gets the canonical service list.
    # Falls through if no overview chunks are indexed yet (e.g. before re-ingest).
    if await _is_broad_service_query(query, intent, collection):
        try:
            _ann_t0 = time.perf_counter()
            _overview_count = await run_db(collection.count)
            overview_results = await run_db(
                collection.query,
                query_embeddings=[query_embedding],
                n_results=min(config.top_k_retrieval, _overview_count or 1),
                where=_SERVICE_OVERVIEW_FILTER,
                include=["documents", "metadatas", "distances"],
            )
            overview_chunks = _add_scores(_parse_results(overview_results))
            if len(overview_chunks) >= MIN_FILTERED_RESULTS:
                log.debug(
                    "Service overview fast-path: %d chunk(s) matched  embed=%.1fms ann=%.1fms",
                    len(overview_chunks), embed_ms,
                    (time.perf_counter() - _ann_t0) * 1000,
                )
                return overview_chunks
            log.debug(
                "Service overview fast-path returned %d chunk(s) — "
                "falling through (re-ingest may be needed)",
                len(overview_chunks),
            )
        except Exception as e:
            log.warning("Service overview filter failed: %s — falling back to ANN", e)

    # Person-name fast-path: when the query names a known leadership member, retrieve
    # the person's entity chunk plus related section chunks from about/leadership pages
    # where heading_context contains the person's name (captures bio paragraphs).
    person_name = await _detect_person_name(query, collection)
    if person_name:
        try:
            _ann_t0 = time.perf_counter()
            _name_count = await run_db(collection.count)
            name_results = await run_db(
                collection.query,
                query_embeddings=[query_embedding],
                n_results=min(3, _name_count or 1),
                where={"$and": [
                    {"person_name": {"$eq": person_name}},
                    {"relationship_type": {"$eq": "entity"}},
                ]},
                include=["documents", "metadatas", "distances"],
            )
            name_chunks = _add_scores(_parse_results(name_results))

            # Augment with bio/section chunks: look for non-entity chunks from
            # about or leadership pages whose heading_context matches this person.
            try:
                _bio_count = await run_db(collection.count)
                bio_results = await run_db(
                    collection.query,
                    query_embeddings=[query_embedding],
                    n_results=min(5, _bio_count or 1),
                    where={"$and": [
                        {"heading_context": {"$eq": person_name}},
                        {"page_type": {"$in": ["about", "leadership"]}},
                        {"relationship_type": {"$ne": "entity"}},
                    ]},
                    include=["documents", "metadatas", "distances"],
                )
                bio_chunks = _add_scores(_parse_results(bio_results))
                name_chunks = name_chunks + bio_chunks
            except Exception:
                pass  # bio augment is best-effort

            if name_chunks:
                log.debug(
                    "Person fast-path: %d chunk(s) for '%s'  embed=%.1fms ann=%.1fms",
                    len(name_chunks), person_name, embed_ms,
                    (time.perf_counter() - _ann_t0) * 1000,
                )
                return name_chunks
        except Exception as e:
            log.warning("Person name filter failed for '%s': %s — falling back to ANN search", person_name, e)

    # Intent-based page-type filter: dynamically loaded from SiteMetadataRegistry
    # (generated by SiteAnalyzer after each crawl). Falls back to unfiltered ANN
    # when registry is empty (first run or uncrawled site).
    page_type_filter = _get_intent_filters().get(intent)
    if page_type_filter:
        try:
            _ann_t0 = time.perf_counter()
            _filtered_count = await run_db(collection.count)
            filtered_results = await run_db(
                collection.query,
                query_embeddings=[query_embedding],
                n_results=min(config.top_k_retrieval, _filtered_count or 1),
                where=page_type_filter,
                include=["documents", "metadatas", "distances"],
            )
            filtered_chunks = _add_scores(_parse_results(filtered_results))
            if len(filtered_chunks) >= MIN_FILTERED_RESULTS:
                log.debug(
                    "Intent filter (%s): %d chunk(s) matched  embed=%.1fms ann=%.1fms",
                    intent, len(filtered_chunks), embed_ms,
                    (time.perf_counter() - _ann_t0) * 1000,
                )
                return filtered_chunks
            log.debug(
                "Intent filter (%s) returned %d chunk(s) < %d — falling back to unfiltered ANN",
                intent, len(filtered_chunks), MIN_FILTERED_RESULTS,
            )
        except Exception as e:
            log.warning("Intent page-type filter failed for '%s': %s — falling back to ANN", intent, e)

    # Global ANN search (unfiltered fallback)
    _ann_t0 = time.perf_counter()
    try:
        _global_count = await run_db(collection.count)
        results = await run_db(
            collection.query,
            query_embeddings=[query_embedding],
            n_results=min(config.top_k_retrieval, _global_count or 1),
            include=["documents", "metadatas", "distances"],
        )
    except Exception as e:
        log.error("pgvector query failed: %s", e)
        return []
    _ann_ms = (time.perf_counter() - _ann_t0) * 1000

    chunks = _parse_results(results)
    chunks = _add_scores(chunks)

    _expand_t0 = time.perf_counter()
    expanded = await _expand_with_context(chunks, collection, query_embedding)
    _expand_ms = (time.perf_counter() - _expand_t0) * 1000

    _total_ms = (time.perf_counter() - _t_start) * 1000
    _chunks_added = len(expanded) - len(chunks)

    log.info(
        "retrieval perf  embed=%.1fms ann=%.1fms expand=%.1fms total=%.1fms"
        "  chunks_before_expand=%d chunks_after_expand=%d context_added=%d",
        embed_ms, _ann_ms, _expand_ms, _total_ms,
        len(chunks), len(expanded), _chunks_added,
    )

    if _METRICS_AVAILABLE:
        pgvector_ann_latency_ms.observe(_ann_ms)
        retrieval_expansion_latency_ms.observe(_expand_ms)
        retrieval_expansion_chunks_added.observe(_chunks_added)
        retrieval_total_latency_ms.observe(_total_ms)

    return expanded


def _parse_results(results: dict) -> List[dict]:
    chunks = []
    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]
    ids = results.get("ids", [[]])[0]

    for i, doc in enumerate(docs):
        chunks.append({
            "id": ids[i] if i < len(ids) else f"chunk_{i}",
            "document": doc,
            "metadata": metas[i] if i < len(metas) else {},
            "distance": distances[i] if i < len(distances) else 1.0,
        })
    return chunks


def _add_scores(chunks: List[dict]) -> List[dict]:
    for chunk in chunks:
        chunk["score"] = max(0.0, 1.0 - chunk.get("distance", 1.0))
    return chunks


async def _expand_with_context(
    chunks: List[dict],
    collection,
    query_embedding: list,
) -> List[dict]:
    """Expand parent hits with their children and child hits with their parent.

    **Optimized**: replaces the former N+1 per-chunk ``collection.query()`` loop
    with a single bulk SQL query via ``collection.fetch_context_chunks()``.

    Query count reduction:
        Before: up to N queries  (one per retrieved chunk, where N = top_k_retrieval)
        After:  1 query          (WHERE parent_url = ANY(...) OR url = ANY(...))

    Behavior is identical to the original:
    - Parent chunks pull in up to 2 child chunks each.
    - Child chunks pull in their parent chunk.
    - Already-seen chunk IDs are deduplicated.
    - Scores are computed from cosine distance against the query embedding.
    - Ordering: retrieved chunks first, then context-expansion chunks appended.
    """
    if not chunks:
        return chunks

    seen_ids: set = {c["id"] for c in chunks}

    # ── Pass 1: collect expansion targets (O(N) scan, no DB calls) ──────────
    parent_urls: List[str] = []       # urls of parent-typed chunks → fetch children
    child_parent_urls: List[str] = [] # parent_urls of child-typed chunks → fetch parents
    seen_parent_urls: set = set()
    seen_child_parent_urls: set = set()

    for chunk in chunks:
        meta = chunk.get("metadata", {})
        rel_type = meta.get("relationship_type", "")

        if rel_type == "parent":
            url = meta.get("url", "")
            if url and url not in seen_parent_urls:
                parent_urls.append(url)
                seen_parent_urls.add(url)

        elif rel_type == "child":
            p_url = meta.get("parent_url", "")
            if p_url and p_url not in seen_child_parent_urls:
                child_parent_urls.append(p_url)
                seen_child_parent_urls.add(p_url)

    if not parent_urls and not child_parent_urls:
        return chunks

    # ── Pass 2: single bulk query (O(1) DB round trips) ─────────────────────
    log.debug(
        "context expansion: 1 bulk query for %d parent_url(s) + %d child_parent_url(s)"
        "  [was: up to %d individual queries]",
        len(parent_urls), len(child_parent_urls),
        len(parent_urls) + len(child_parent_urls),
    )

    try:
        context_rows = await run_db(
            collection.fetch_context_chunks,
            parent_urls=parent_urls,
            child_parent_urls=child_parent_urls,
            query_vec=query_embedding,
        )
    except AttributeError:
        # Fallback for test doubles / legacy collection objects that don't yet
        # implement fetch_context_chunks.  Degrades gracefully — no crash.
        log.warning(
            "collection.fetch_context_chunks() not available — "
            "context expansion skipped (upgrade PgVectorCollection)"
        )
        return chunks
    except Exception as exc:
        log.warning("Bulk context expansion failed: %s — returning without expansion", exc)
        return chunks

    # ── Pass 3: deduplicate and attach scores ────────────────────────────────
    extra: List[dict] = []
    for row in context_rows:
        if row["id"] not in seen_ids:
            extra.append(_add_scores([row])[0])
            seen_ids.add(row["id"])

    log.debug(
        "context expansion done: +%d context chunk(s) appended  total=%d",
        len(extra), len(chunks) + len(extra),
    )
    return chunks + extra
