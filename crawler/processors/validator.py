"""Schema validation and quality checks for crawled documents."""

from __future__ import annotations

from crawler.config import CrawlerConfig
from crawler.models import CrawledDocument


def meets_quality_threshold(doc: CrawledDocument, config: CrawlerConfig) -> bool:
    """Return True if the document meets minimum quality requirements."""
    if len(doc.content.full_text) < config.min_content_length:
        return False
    if not doc.metadata.title or doc.metadata.title == "Untitled":
        # Allow through — title alone shouldn't disqualify
        pass
    return True
