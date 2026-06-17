"""Merge child page content into parent documents to build pages_enriched.jsonl."""

from __future__ import annotations

import logging
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from crawler.models import (
    ChildContext,
    CrawledDocument,
    EnrichedDocument,
    PageGraphEdge,
)

log = logging.getLogger(__name__)


class ContextMerger:
    def __init__(self, output_dir: str):
        self._output_dir = Path(output_dir)

    def build_enriched_documents(self) -> int:
        """Build pages_enriched.jsonl from pages.jsonl + page_graph.jsonl."""
        pages_path = self._output_dir / "pages.jsonl"
        graph_path = self._output_dir / "page_graph.jsonl"
        output_path = self._output_dir / "pages_enriched.jsonl"

        if not pages_path.exists():
            log.warning("pages.jsonl not found — nothing to enrich")
            return 0

        pages = _load_pages(pages_path)
        log.info(f"Loaded {len(pages)} pages")

        adjacency: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
        if graph_path.exists():
            for edge in _load_edges(graph_path):
                adjacency[edge.parent_url].append((edge.child_url, edge.link_text))

        # Build reclassification sets for children of listing-index pages.
        # URLs classified as generic "page" that are direct children of a blog_index
        # get promoted to blog_post; children of case_studies_index get promoted to case_study.
        blog_post_urls: set = set()
        case_study_urls: set = set()
        for parent_url, doc in pages.items():
            if doc.metadata.page_type == "blog_index":
                for child_url, _ in adjacency.get(parent_url, []):
                    if child_url in pages and pages[child_url].metadata.page_type == "page":
                        blog_post_urls.add(child_url)
            elif doc.metadata.page_type == "case_studies_index":
                for child_url, _ in adjacency.get(parent_url, []):
                    if child_url in pages and pages[child_url].metadata.page_type == "page":
                        case_study_urls.add(child_url)
        if blog_post_urls:
            log.info("Reclassifying %d pages to blog_post via graph parentage", len(blog_post_urls))
        if case_study_urls:
            log.info("Reclassifying %d pages to case_study via graph parentage", len(case_study_urls))

        count = 0
        with open(output_path, "w", encoding="utf-8") as f:
            for url in pages:
                try:
                    enriched = _build_enriched_flat(url, pages, adjacency, blog_post_urls, case_study_urls)
                    f.write(enriched.model_dump_json() + "\n")
                    count += 1
                except Exception as e:
                    log.error(f"Failed to enrich {url}: {e}")

        log.info(f"Wrote {count} enriched documents to {output_path}")
        return count


def _build_enriched_flat(
    url: str,
    pages: Dict[str, CrawledDocument],
    adjacency: Dict[str, List[Tuple[str, str]]],
    blog_post_urls: Optional[set] = None,
    case_study_urls: Optional[set] = None,
) -> EnrichedDocument:
    """Build an EnrichedDocument for every page with one level of child context only."""
    doc = pages[url]
    children_data = adjacency.get(url, [])

    def _reclassify(doc_url: str, doc_meta):
        if blog_post_urls and doc_url in blog_post_urls:
            return doc_meta.model_copy(update={"page_type": "blog_post"})
        if case_study_urls and doc_url in case_study_urls:
            return doc_meta.model_copy(update={"page_type": "case_study"})
        return doc_meta

    metadata = _reclassify(url, doc.metadata)

    child_contexts: List[ChildContext] = []
    for child_url, link_text in children_data:
        if child_url in pages:
            child_doc = pages[child_url]
            child_meta = _reclassify(child_url, child_doc.metadata)
            child_contexts.append(ChildContext(
                id=child_doc.id,
                url=child_doc.url,
                link_text=link_text,
                metadata=child_meta,
                content=child_doc.content,
                child_context=[],
            ))

    return EnrichedDocument(
        id=doc.id,
        url=doc.url,
        parent_url=doc.parent_url,
        crawled_at=doc.crawled_at,
        content_hash=doc.content_hash,
        metadata=metadata,
        content=doc.content,
        links=doc.links,
        child_context=child_contexts,
        crawl_status=doc.crawl_status,
    )


def _build_enriched(
    url: str,
    pages: Dict[str, CrawledDocument],
    adjacency: Dict[str, List[Tuple[str, str]]],
    visited: Optional[set] = None,
) -> EnrichedDocument:
    if visited is None:
        visited = set()
    visited.add(url)

    doc = pages[url]
    children_data = adjacency.get(url, [])

    child_contexts: List[ChildContext] = []
    for child_url, link_text in children_data:
        if child_url in pages and child_url not in visited:
            try:
                child_enriched = _build_enriched(child_url, pages, adjacency, visited.copy())
                child_context = ChildContext(
                    id=child_enriched.id,
                    url=child_enriched.url,
                    link_text=link_text,
                    metadata=child_enriched.metadata,
                    content=child_enriched.content,
                    child_context=child_enriched.child_context,
                )
                child_contexts.append(child_context)
            except Exception as e:
                log.warning(f"Failed to build child context for {child_url}: {e}")

    return EnrichedDocument(
        id=doc.id,
        url=doc.url,
        parent_url=doc.parent_url,
        crawled_at=doc.crawled_at,
        content_hash=doc.content_hash,
        metadata=doc.metadata,
        content=doc.content,
        links=doc.links,
        child_context=child_contexts,
        crawl_status=doc.crawl_status,
    )


def _load_pages(path: Path) -> Dict[str, CrawledDocument]:
    pages: Dict[str, CrawledDocument] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    doc = CrawledDocument.model_validate_json(line)
                    pages[doc.url] = doc
                except Exception as e:
                    log.warning(f"Failed to parse page: {e}")
    return pages


def _load_edges(path: Path) -> List[PageGraphEdge]:
    edges = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    edges.append(PageGraphEdge.model_validate_json(line))
                except Exception:
                    pass
    return edges
