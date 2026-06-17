"""Answerability check — filters suggested questions by retrieval coverage."""

from __future__ import annotations

import logging
from typing import Any, Optional

from chatbot.db.pgvector_client import run_db

log = logging.getLogger(__name__)

# Static fallback mapping — used when SiteMetadataRegistry has no data yet.
# Registry values override these after the first successful crawl.
_INTENT_TYPE_FILTERS: dict = {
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
    "leadership_query":  {"entity_type": {"$eq": "person"}},
    "testimonials_query": {"page_type": {"$in": ["about"]}},
}


def _get_intent_type_filters() -> dict:
    """Load intent → page_type filters from SiteMetadataRegistry.

    Falls back to an empty dict when no crawl has run yet, so the answerability
    check uses unfiltered global ANN (safe for any new site).
    """
    try:
        from chatbot.site_metadata_registry import SiteMetadataRegistry
        registry = SiteMetadataRegistry.get_instance()
        if registry and not registry.is_empty():
            return registry.get_intent_filters()
    except Exception:
        pass
    return {}

# At least this fraction of the top-N retrieved chunks must clear the threshold.
# With n_results=4 and fraction=0.50, at least 2 chunks must pass.
_MIN_PASSING_FRACTION = 0.50


async def is_answerable(
    question: str,
    embedder: Any,
    collection: Any,
    min_score: float = 0.65,
    intent: Optional[str] = None,
    n_results: int = 4,
) -> bool:
    """Return True only if multiple high-scoring chunks exist for this question.

    Improvements over v1:
    - Scopes ANN to intent-matched page types (same as retriever) so topic-area
      matches on unrelated chunks no longer inflate scores.
    - Requires N_MIN = ceil(n_results * 0.50) chunks to pass, not just 1.
    - Falls back to global ANN if the scoped search returns < 2 results.
    - Falls back to True on infrastructure error (never silently drops a question).
    """
    try:
        vector = await embedder.embed(question)
        if not vector:
            return True

        # Merge static defaults with registry overrides (registry takes priority)
        merged = {**_INTENT_TYPE_FILTERS, **_get_intent_type_filters()}
        where_filter = merged.get(intent) if intent else None
        distances: list = []

        if where_filter:
            try:
                scoped = await run_db(
                    collection.query,
                    query_embeddings=[vector],
                    n_results=n_results,
                    where=where_filter,
                    include=["distances"],
                )
                distances = scoped.get("distances", [[]])[0]
            except Exception:
                distances = []  # fall through to global ANN

        if len(distances) < 2:
            global_results = await run_db(
                collection.query,
                query_embeddings=[vector],
                n_results=n_results,
                include=["distances"],
            )
            distances = global_results.get("distances", [[]])[0]

        if not distances:
            return False

        scores = [max(0.0, 1.0 - d) for d in distances]
        min_passing = max(1, int(len(scores) * _MIN_PASSING_FRACTION))
        passing = sum(1 for s in scores if s >= min_score)

        result = passing >= min_passing
        log.debug(
            "Answerability[%s] %r: scores=%s passing=%d/%d threshold=%.2f → %s",
            intent, question[:60], [f"{s:.2f}" for s in scores],
            passing, min_passing, min_score, result,
        )
        return result

    except Exception as e:
        log.debug("Answerability check error for %r: %s — defaulting to True", question, e)
        return True
